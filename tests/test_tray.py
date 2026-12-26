"""Sağ alttaki simge: konum hesabı, tıklamalar, kapatınca gizlenme ve çıkış."""

import sys
from types import SimpleNamespace

import pytest

from xyrox_voice import tray, ui

SCREEN = (0, 0, 1920, 1040)             # görev çubuğu altta
PANEL = (425, 750)


@pytest.mark.parametrize("anchor, area, expected", [
    ((1700, 1060), SCREEN, (1487, 282)),                        # altta: çubuğun hemen üstü
    ((1910, 1060), SCREEN, (1487, 282)),                        # köşede ekrandan taşmaz
    ((1000, 20), (0, 40, 1920, 1080), (788, 48)),               # üstte
    ((30, 1000), (60, 0, 1920, 1080), (68, 250)),               # solda
    ((-200, 1060), (-1920, 0, 0, 1040), (-433, 282)),           # soldaki ikinci ekran
])
def test_panel_stays_on_screen(anchor, area, expected):
    x, y = tray.place(anchor, PANEL, area, 8)
    assert (x, y) == expected
    assert area[0] <= x and x + PANEL[0] <= area[2] and area[1] <= y and y + PANEL[1] <= area[3]


def test_panel_taller_than_the_screen_keeps_its_top_visible():
    assert tray.place((900, 700), (425, 750), (0, 0, 1366, 720), 8)[1] == 0


@pytest.fixture
def icon(monkeypatch):
    seen = []
    item = tray.TrayIcon("Xyron", lambda *event: seen.append(event))
    item._user32 = SimpleNamespace(SetForegroundWindow=lambda _h: None)
    item._restarted, item.seen, item.sent, item.works = 0xC123, seen, [], True
    monkeypatch.setattr(item, "_notify", lambda action: item.sent.append(action) or item.works)
    monkeypatch.setattr(tray.time, "sleep", lambda _s: None)
    return item


def click(icon, event, x, y):
    icon._on_message(1, tray.WM_ICON, (y & 0xFFFF) << 16 | (x & 0xFFFF), tray.ICON_ID << 16 | event)


def test_clicks_are_reported_with_their_position(icon):
    click(icon, tray.NIN_SELECT, 1700, 1060)
    click(icon, tray.WM_CONTEXTMENU, -200, 1060)        # ikinci ekran solda: eksi koordinat
    click(icon, 0x200, 5, 5)                            # fare hareketi sayılmaz
    assert icon.seen == [("click", (1700, 1060)), ("menu", (-200, 1060))]


def test_icon_returns_after_explorer_restarts_only_while_visible(icon):
    icon._on_message(1, icon._restarted, 0, 0)
    assert icon.sent == []
    assert icon._on_message(1, tray.WM_SHOW_ICON, 0, 0)
    icon.sent.clear()
    icon._on_message(1, icon._restarted, 0, 0)
    assert tray.NIM_ADD in icon.sent


def test_show_reports_failure(icon):
    icon.works = False
    assert not icon._on_message(1, tray.WM_SHOW_ICON, 0, 0)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 penceresi")
def test_real_window_receives_the_open_request(monkeypatch):
    import threading
    monkeypatch.setattr(tray, "WINDOW_CLASS", "XyronVoiceChangerTrayTest")      # açık programa gitmesin
    opened = threading.Event()
    item = tray.TrayIcon("Xyron test", lambda name, _point: name == "open" and opened.set())
    item.start()
    try:
        assert tray.ask_to_open()
        assert opened.wait(3)
    finally:
        item.stop()
    assert item._hwnd is None


# ---------------------------------------------------------------- pencere kapanınca
class FakeController:
    summary = "Xyron\nses"
    save = None

    def __init__(self):
        self.took = []

    def tick(self, take_events=True):
        self.took.append(take_events)
        return {}


@pytest.fixture
def background(monkeypatch):
    item = ui.Background(FakeController(), SimpleNamespace(native=None))
    item.jobs_run = []
    monkeypatch.setattr(item, "run", item.jobs_run.append)
    monkeypatch.setattr(item._tray, "show", lambda: True)
    return item


def close(background, reason="UserClosing"):
    args = SimpleNamespace(CloseReason=reason, Cancel=False)
    sender = SimpleNamespace(hides=0)
    sender.Hide = lambda: setattr(sender, "hides", sender.hides + 1)
    background._on_main_closing(sender, args)
    return args.Cancel, sender.hides


def test_close_button_hides_the_window(background):
    assert close(background) == (True, 1)
    assert background.hidden


@pytest.mark.parametrize("reason", ["WindowsShutDown", "TaskManagerClosing", "ApplicationExitCall"])
def test_windows_can_still_shut_down(background, reason):
    assert close(background, reason) == (False, 0)
    assert not background.hidden


def test_window_really_closes_without_an_icon(background, monkeypatch):
    """Simge eklenemediyse gizlemek programı ulaşılmaz bırakırdı."""
    monkeypatch.setattr(background._tray, "show", lambda: False)
    assert close(background) == (False, 0)


def test_quit_is_not_turned_into_hiding(background):
    background._quitting = True
    assert close(background) == (False, 0)


def test_clicking_the_icon_again_closes_the_panel(background, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(ui.time, "monotonic", lambda: now[0])
    background._on_tray("click", (0, 0))
    assert len(background.jobs_run) == 1
    background.panel_open = True
    background._on_panel_deactivate(SimpleNamespace(Hide=lambda: None), None)
    now[0] += 0.1
    background._on_tray("click", (0, 0))                # aynı tıklama: yeniden açılmaz
    assert len(background.jobs_run) == 1
    now[0] += 1
    background._on_tray("click", (0, 0))
    assert len(background.jobs_run) == 2


def test_notifications_go_to_the_visible_window(background):
    main, panel = ui.Bridge(background.controller), ui.PanelBridge(background.controller, background)
    main._background = background
    main.tick(), panel.tick()
    background.hidden = background.panel_open = True
    main.tick(), panel.tick()
    assert background.controller.took == [True, False, False, True]


def test_panel_cannot_reach_other_actions(background):
    with pytest.raises(ValueError):
        ui.PanelBridge(background.controller, background).act("delete_preset", "x")
