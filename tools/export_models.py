"""Neural ses dönüştürme ağlarını ONNX'e çevirir (sadece geliştirme aracı, uygulamaya girmez).

Girdi  (models_src/):
  contentvec.bin + contentvec_config.json   lengyue233/content-vec-best          (MIT)
  f0G48k.pth                                lj1995/VoiceConversionWebUI v2 genel ağ (MIT)
Çıktı  (xyrox_voice/models/):
  content.onnx     16 kHz ses -> konuşmacıdan bağımsız içerik (50 kare/sn, 768 boyut)
  generator.onnx   içerik + perde + ses kimliği -> 48 kHz ses
  speakers.npy     ağın eğitildiği 109 konuşmacının kimlik vektörleri
  pitch.onnx       SwiftF0 paketinden olduğu gibi kopyalanır (MIT; `pip install swift-f0`)
Bu araç üretmez, sürüm zip'inden alınır:
  primer.npy       1 sn sentetik konuşma; içerik ağının ilk kelimedeki bağlamı

Gerekenler: torch, transformers, onnx, onnxruntime (.venv-export içinde)
Kullanım: .venv-export\\Scripts\\python.exe tools\\export_models.py
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import onnx
import torch
import torch.nn.functional as F
from onnx import TensorProto, helper, numpy_helper
from torch import nn

ROOT = Path(__file__).resolve().parent.parent
HIDDEN, HALF, HEADS, REL_WINDOW = 192, 96, 2, 10
UPSAMPLE = ((12, 24), (10, 20), (2, 4), (2, 4))
KERNELS, DILATIONS = (3, 7, 11), (1, 3, 5)
SLOPE = 0.1
DROP_LEFT, DROP_RIGHT = 7, 4    # ilk katmandan sonra atılan kenar kareleri (neural.py ile aynı)


# ------------------------------------------------------------------ üretici ağ (VITS + NSF-HiFiGAN)
class ChannelNorm(nn.Module):
    def __init__(self, channels: int) -> None:
        super().__init__()
        self.gamma = nn.Parameter(torch.ones(channels))
        self.beta = nn.Parameter(torch.zeros(channels))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = F.layer_norm(x.transpose(1, 2), self.gamma.shape, self.gamma, self.beta, 1e-5)
        return y.transpose(1, 2)


class RelativeAttention(nn.Module):
    """Göreli konumlu öz-dikkat; pencere dışındaki konumların gömmesi sıfırdır."""

    def __init__(self) -> None:
        super().__init__()
        self.dim = HIDDEN // HEADS
        for name in ("conv_q", "conv_k", "conv_v", "conv_o"):
            setattr(self, name, nn.Conv1d(HIDDEN, HIDDEN, 1))
        self.emb_rel_k = nn.Parameter(torch.zeros(1, 2 * REL_WINDOW + 1, self.dim))
        self.emb_rel_v = nn.Parameter(torch.zeros(1, 2 * REL_WINDOW + 1, self.dim))

    def _heads(self, x: torch.Tensor) -> torch.Tensor:
        return x.reshape(1, HEADS, self.dim, -1).transpose(2, 3)

    def forward(self, x: torch.Tensor, rel: torch.Tensor) -> torch.Tensor:
        q, k, v = self._heads(self.conv_q(x)), self._heads(self.conv_k(x)), self._heads(self.conv_v(x))
        q = q / math.sqrt(self.dim)
        rel_k = F.pad(self.emb_rel_k[0], (0, 0, 1, 1))[rel]          # [T, T, d]
        rel_v = F.pad(self.emb_rel_v[0], (0, 0, 1, 1))[rel]
        scores = q @ k.transpose(-2, -1)
        scores = scores + (q[0].transpose(0, 1) @ rel_k.transpose(1, 2)).transpose(0, 1).unsqueeze(0)
        weights = scores.softmax(-1)
        out = weights @ v
        out = out + (weights[0].transpose(0, 1) @ rel_v).transpose(0, 1).unsqueeze(0)
        return self.conv_o(out.transpose(2, 3).reshape(1, HIDDEN, -1))


class FeedForward(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.conv_1 = nn.Conv1d(HIDDEN, 768, 3, padding=1)
        self.conv_2 = nn.Conv1d(768, HIDDEN, 3, padding=1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.conv_2(torch.relu(self.conv_1(x)))


class Encoder(nn.Module):
    def __init__(self, layers: int = 6) -> None:
        super().__init__()
        self.attn_layers = nn.ModuleList(RelativeAttention() for _ in range(layers))
        self.norm_layers_1 = nn.ModuleList(ChannelNorm(HIDDEN) for _ in range(layers))
        self.ffn_layers = nn.ModuleList(FeedForward() for _ in range(layers))
        self.norm_layers_2 = nn.ModuleList(ChannelNorm(HIDDEN) for _ in range(layers))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        steps = torch.arange(x.shape[2])
        rel = (steps[None] - steps[:, None]).clamp(-REL_WINDOW - 1, REL_WINDOW + 1) + REL_WINDOW + 1
        for attn, n1, ffn, n2 in zip(self.attn_layers, self.norm_layers_1, self.ffn_layers,
                                     self.norm_layers_2):
            x = n1(x + attn(x, rel))
            x = n2(x + ffn(x))
        return x


class TextEncoder(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.emb_phone = nn.Linear(768, HIDDEN)
        self.emb_pitch = nn.Embedding(256, HIDDEN)
        self.encoder = Encoder()
        self.proj = nn.Conv1d(HIDDEN, 2 * HIDDEN, 1)

    def forward(self, phone: torch.Tensor, pitch: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        x = (self.emb_phone(phone) + self.emb_pitch(pitch)) * math.sqrt(HIDDEN)
        x = self.encoder(F.leaky_relu(x, SLOPE).transpose(1, 2))
        mean, logs = self.proj(x).split(HIDDEN, 1)
        return mean, logs


class WaveNet(nn.Module):
    def __init__(self, layers: int = 3) -> None:
        super().__init__()
        self.cond_layer = nn.Conv1d(256, 2 * HIDDEN * layers, 1)
        self.in_layers = nn.ModuleList(nn.Conv1d(HIDDEN, 2 * HIDDEN, 5, padding=2)
                                       for _ in range(layers))
        self.res_skip_layers = nn.ModuleList(
            nn.Conv1d(HIDDEN, HIDDEN * (2 if i < layers - 1 else 1), 1) for i in range(layers))

    def forward(self, x: torch.Tensor, g: torch.Tensor) -> torch.Tensor:
        cond = self.cond_layer(g).split(2 * HIDDEN, 1)
        skip = 0.0
        for i, (conv, res_skip) in enumerate(zip(self.in_layers, self.res_skip_layers)):
            a, b = (conv(x) + cond[i]).split(HIDDEN, 1)
            y = res_skip(torch.tanh(a) * torch.sigmoid(b))
            if i < len(self.in_layers) - 1:
                x = x + y[:, :HIDDEN]
                skip = skip + y[:, HIDDEN:]
            else:
                skip = skip + y
        return skip


class Coupling(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.pre = nn.Conv1d(HALF, HIDDEN, 1)
        self.enc = WaveNet()
        self.post = nn.Conv1d(HIDDEN, HALF, 1)

    def forward(self, x: torch.Tensor, g: torch.Tensor) -> torch.Tensor:
        """Ters yön: önce kanalları çevir (Flip), sonra ortalamayı çıkar."""
        x0, x1 = x.flip(1).split(HALF, 1)
        return torch.cat((x0, x1 - self.post(self.enc(self.pre(x0), g))), 1)


class Flow(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.flows = nn.ModuleDict({str(i): Coupling() for i in (0, 2, 4, 6)})

    def forward(self, z: torch.Tensor, g: torch.Tensor) -> torch.Tensor:
        for i in ("6", "4", "2", "0"):
            z = self.flows[i](z, g)
        return z


class ResBlock(nn.Module):
    def __init__(self, ch: int, k: int) -> None:
        super().__init__()
        self.convs1 = nn.ModuleList(nn.Conv1d(ch, ch, k, dilation=d, padding=d * (k - 1) // 2)
                                    for d in DILATIONS)
        self.convs2 = nn.ModuleList(nn.Conv1d(ch, ch, k, padding=(k - 1) // 2) for _ in DILATIONS)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        for c1, c2 in zip(self.convs1, self.convs2):
            x = x + c2(F.leaky_relu(c1(F.leaky_relu(x, SLOPE)), SLOPE))
        return x


class Upsample(nn.Module):
    """Çekirdeği adımın iki katı olan ters evrişim: 2'lik evrişim + yeniden dizme (aynı sonuç)."""

    def __init__(self, cin: int, cout: int, rate: int) -> None:
        super().__init__()
        self.rate, self.cout = rate, cout
        self.conv = nn.Conv1d(cin, cout * rate, 2, padding=1, bias=False)
        self.bias = nn.Parameter(torch.zeros(1, cout, 1))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = self.conv(x).reshape(1, self.cout, self.rate, -1).transpose(2, 3)
        y = y.reshape(1, self.cout, -1)
        return y[:, :, self.rate // 2:-(self.rate // 2)] + self.bias

    @staticmethod
    def convert_weight(w: torch.Tensor, rate: int) -> torch.Tensor:
        cin, cout, _ = w.shape
        late = w[:, :, rate:].permute(1, 2, 0).reshape(cout * rate, cin)   # önceki kareden gelen
        early = w[:, :, :rate].permute(1, 2, 0).reshape(cout * rate, cin)  # aynı kareden gelen
        return torch.stack((late, early), -1)


class SourceMix(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.l_linear = nn.Linear(1, 1)


class Decoder(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.m_source = SourceMix()
        self.conv_pre = nn.Conv1d(HIDDEN, 512, 7, padding=3)
        self.cond = nn.Conv1d(256, 512, 1)
        self.ups, self.noise_convs, self.resblocks = nn.ModuleList(), nn.ModuleList(), nn.ModuleList()
        for i, (rate, _) in enumerate(UPSAMPLE):
            ch = 512 >> (i + 1)
            self.ups.append(Upsample(2 * ch, ch, rate))
            stride = math.prod(r for r, _ in UPSAMPLE[i + 1:])
            self.noise_convs.append(nn.Conv1d(1, ch, 2 * stride, stride, stride // 2)
                                    if stride > 1 else nn.Conv1d(1, ch, 1))
            self.resblocks.extend(ResBlock(ch, k) for k in KERNELS)
        self.conv_post = nn.Conv1d(32, 1, 7, padding=3, bias=False)

    @staticmethod
    def convert_state(state: dict[str, torch.Tensor]) -> dict[str, torch.Tensor]:
        """Eğitilmiş ters evrişim ağırlıklarını Upsample yerleşimine taşır."""
        out = {}
        for key, value in state.items():
            up = re.fullmatch(r"dec\.ups\.(\d)\.(weight|bias)", key)
            if up and up[2] == "weight":
                out[f"dec.ups.{up[1]}.conv.weight"] = Upsample.convert_weight(
                    value, UPSAMPLE[int(up[1])][0])
            elif up:
                out[key] = value.reshape(1, -1, 1)
            else:
                out[key] = value
        return out

    def forward(self, z: torch.Tensor, source: torch.Tensor, g: torch.Tensor) -> torch.Tensor:
        """Geniş kenar payına sadece ilk katman ihtiyaç duyar; asıl yük sonrakilerde olduğu için
        pay oradan sonra atılır. Çıktı girdiden DROP_LEFT + DROP_RIGHT kare kısadır."""
        source = torch.tanh(self.m_source.l_linear(source.transpose(1, 2))).transpose(1, 2)
        x = self.conv_pre(z) + self.cond(g)
        for i, (up, noise_conv) in enumerate(zip(self.ups, self.noise_convs)):
            x = up(F.leaky_relu(x, SLOPE)) + noise_conv(source)
            x = sum(block(x) for block in self.resblocks[3 * i:3 * i + 3]) / 3.0
            if i == 0:
                rate = UPSAMPLE[0][0]
                x = x[:, :, DROP_LEFT * rate:-DROP_RIGHT * rate]
                source = source[:, :, DROP_LEFT * 480:-DROP_RIGHT * 480]
        return torch.tanh(self.conv_post(F.leaky_relu(x)))


class VoiceGenerator(nn.Module):
    """Uyarım (sinüs) ve gürültü dışarıdan verilir: parçalar arasında faz sürekliliği böyle korunur.

    phone  [1, T, 768]   içerik (100 kare/sn)       pitch  [1, T]        1..255 perde sınıfı
    noise  [1, 192, F]   gizli gürültü              source [1, 1, 480*D] uyarım sinyali
    voice  [1, 256, 1]   ses kimliği                F, D: sondan kaç kare işleneceği (D <= F <= T)
    """

    def __init__(self) -> None:
        super().__init__()
        self.enc_p, self.flow, self.dec = TextEncoder(), Flow(), Decoder()

    def forward(self, phone, pitch, noise, source, voice):
        mean, logs = self.enc_p(phone, pitch)
        frames = noise.shape[2]
        z = self.flow(mean[:, :, -frames:] + torch.exp(logs[:, :, -frames:]) * noise, voice)
        z = z[:, :, -(source.shape[2] // 480):]
        return self.dec(z, source, voice)


def merge_weight_norm(state: dict[str, torch.Tensor]) -> dict[str, torch.Tensor]:
    merged = {}
    for key, value in state.items():
        if key.endswith(".weight_g"):
            v = state[key[:-1] + "v"].float()
            norm = v.flatten(1).norm(dim=1).reshape(-1, 1, 1)
            merged[key[:-2]] = value.float() * v / norm
        elif not key.endswith(".weight_v"):
            merged[key] = value.float()
    return merged


class ContentEncoder(nn.Module):
    def __init__(self, hubert: nn.Module) -> None:
        super().__init__()
        self.hubert = hubert

    def forward(self, audio: torch.Tensor) -> torch.Tensor:
        return self.hubert(audio).last_hidden_state


def store_as_half(path: Path) -> None:
    """Ağırlıkları yarım duyarlıkta saklar, hesabı tam duyarlıkta bırakır: dosya yarıya iner.

    ONNX Runtime bu dönüşümleri açılışta bir kez yapıp sabitler; çalışma hızı değişmez.
    """
    model = onnx.load(str(path))
    casts, kept = [], []
    for init in model.graph.initializer:
        array = numpy_helper.to_array(init)
        if init.data_type != TensorProto.FLOAT or array.size < 1024:
            kept.append(init)
            continue
        half_name = init.name + "_half"
        kept.append(numpy_helper.from_array(array.astype(np.float16), half_name))
        casts.append(helper.make_node("Cast", [half_name], [init.name], to=TensorProto.FLOAT))
    del model.graph.initializer[:]
    model.graph.initializer.extend(kept)
    nodes = casts + list(model.graph.node)
    del model.graph.node[:]
    model.graph.node.extend(nodes)
    onnx.checker.check_model(model)
    onnx.save(model, str(path))


def export_generator(src: Path, dst: Path) -> None:
    state = merge_weight_norm(torch.load(src / "f0G48k.pth", map_location="cpu",
                                         weights_only=True)["model"])
    np.save(dst / "speakers.npy", state.pop("emb_g.weight").numpy().astype(np.float32))
    state = {k: v for k, v in state.items() if not k.startswith("enc_q.")}
    net = VoiceGenerator().eval()
    net.load_state_dict(Decoder.convert_state(state), strict=True)
    t, f, d = 120, 60, 40
    args = (torch.randn(1, t, 768), torch.randint(1, 255, (1, t)), torch.randn(1, HIDDEN, f),
            torch.randn(1, 1, 480 * d), torch.randn(1, 256, 1))
    out = dst / "generator.onnx"
    torch.onnx.export(net, args, str(out), dynamo=False, opset_version=17,
                      input_names=["phone", "pitch", "noise", "source", "voice"],
                      output_names=["audio"],
                      dynamic_axes={"phone": {1: "T"}, "pitch": {1: "T"}, "noise": {2: "F"},
                                    "source": {2: "S"}, "audio": {2: "A"}})
    store_as_half(out)


def quantize_products(path: Path) -> None:
    """Matris çarpımlarını 8 bite indirir: içerik ağı ~%35 hızlanır, çıkan ses değişmez.

    Ağırlıklar işaretsizdir (U8): işaretli tür, VNNI'siz işlemcilerde ara toplamı taşırır.
    """
    from onnxruntime.quantization import QuantType, quantize_dynamic
    quantize_dynamic(str(path), str(path), op_types_to_quantize=["MatMul"],
                     weight_type=QuantType.QUInt8, extra_options={"MatMulConstBOnly": True})


def export_content(src: Path, dst: Path) -> None:
    from transformers import HubertConfig, HubertModel
    config = HubertConfig.from_json_file(str(src / "contentvec_config.json"))
    config._attn_implementation = "eager"
    hubert = HubertModel(config)
    state = torch.load(src / "contentvec.bin", map_location="cpu", weights_only=True)
    missing, unexpected = hubert.load_state_dict(
        {k.removeprefix("hubert."): v for k, v in state.items()}, strict=False)
    unexpected = [k for k in unexpected if not k.startswith("final_proj")]
    # Ağırlık normu yeni sürümlerde farklı adla saklanır; ad farkını elle eşle.
    prefix = "encoder.pos_conv_embed.conv."
    renames = {prefix + "parametrizations.weight.original0": prefix + "weight_g",
               prefix + "parametrizations.weight.original1": prefix + "weight_v"}
    for key in list(missing):
        if key in renames and renames[key] in unexpected:
            hubert.state_dict()[key].copy_(state.get(renames[key], state.get("hubert." + renames[key])))
            missing.remove(key)
            unexpected.remove(renames[key])
    missing = [k for k in missing if k != "masked_spec_embed"]
    if missing or unexpected:
        raise SystemExit(f"content encoder weights do not match: {missing} {unexpected}")
    out = dst / "content.onnx"
    net = ContentEncoder(hubert.eval())
    torch.onnx.export(net, (torch.randn(1, 32000) * 0.1,), str(out), dynamo=False, opset_version=17,
                      input_names=["audio"], output_names=["phone"],
                      dynamic_axes={"audio": {1: "N"}, "phone": {1: "P"}})
    quantize_products(out)
    store_as_half(out)


def copy_pitch_network(dst: Path) -> None:
    spec = importlib.util.find_spec("swift_f0")
    if spec is None or spec.origin is None:
        print("swift-f0 is not installed: pitch.onnx was not copied", file=sys.stderr)
        return
    shutil.copy2(Path(spec.origin).parent / "model.onnx", dst / "pitch.onnx")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--src", type=Path, default=ROOT / "models_src")
    parser.add_argument("--dst", type=Path, default=ROOT / "xyrox_voice" / "models")
    args = parser.parse_args()
    for name in ("contentvec.bin", "contentvec_config.json", "f0G48k.pth"):
        if not (args.src / name).is_file():
            print(f"Missing model source: {args.src / name}", file=sys.stderr)
            return 2
    args.dst.mkdir(parents=True, exist_ok=True)
    with torch.no_grad():
        export_generator(args.src, args.dst)
        export_content(args.src, args.dst)
    copy_pitch_network(args.dst)
    for f in sorted(args.dst.iterdir()):
        print(f"{f.name:<16} {f.stat().st_size / 1e6:7.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
