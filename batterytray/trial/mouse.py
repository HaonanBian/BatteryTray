"""One WebView opening owns one mouse handle, used only by its worker."""

from __future__ import annotations

import queue
import threading

from ..drivers import kerisble, mouseadapter, mouseconfig
from ..mouseui import default_stages, function_label, settings_complete


class MouseSession:
    def __init__(self, window, device, open_id, *, read_only=False):
        self.window = window
        self.device = device
        self.open_id = open_id
        self.read_only = read_only
        self._ble = (device.connection.startswith("蓝牙") and bool(device.address)
                     and kerisble.is_keris(device.original_name))
        self.state = self._state("loading")
        self._commands = queue.SimpleQueue()
        self._closed = threading.Event()
        self.worker = threading.Thread(target=self._run, daemon=True)

    def _state(self, phase, **fields):
        return dict(openId=self.open_id, name=self.device.name, connection=self.device.subtitle,
                    phase=phase, **fields)

    def close(self):
        self._closed.set()
        self._commands.put(None)

    def disconnected(self):
        if self._closed.is_set():
            return
        # Retire this handle and ignore pending completions from the old link.
        self.close()
        reason = "请重新连接鼠标，刷新设备列表后再打开设置。"
        if self.state["phase"] == "writing":
            reason = "未能确认写入结果。" + reason
        self.state = self._state("failed", offline=True, reason=reason)
        self.state["connection"] = "未连接"
        self.window.send("mouseState", mouseState=self.state)

    def _publish(self, state):
        if self._closed.is_set() or self.window._closing:
            return
        self.state = state
        self.window.send("mouseState", mouseState=state)
        if self._ble:
            self.window.remember_keris(self.device, state)
        if state.get("notice") or state["phase"] == "failed":
            self.window.app.request_refresh()

    def action(self, event):
        if self._closed.is_set() or self.state["phase"] in ("loading", "writing"):
            return
        action = event.get("action")
        if self._ble and action in ("factory", "resetButtons"):
            return
        if action == "retry":
            self._publish(self._state("loading"))
        elif (self.state.get("editable") and action in ("apply", "factory", "resetButtons")
              and (action == "apply" or event.get("confirmed") is True)):
            self._publish(dict(self.state, phase="writing", editable=False))
        else:
            return
        self._commands.put(event)

    def _run(self):
        controller = None
        event = {"action": "retry"}
        try:
            while event is not None and not self._closed.is_set():
                action = event["action"]
                try:
                    if action == "retry":
                        if self._ble and not self.device.connected:
                            raise mouseadapter.MouseSettingsError("这条月刃记录未连接，请刷新设备列表后选择已连接的鼠标。")
                        if controller is not None:
                            controller.close()
                            controller = None
                        controller = mouseadapter.open_mouse(
                            self.device.original_name, self.device.product_id,
                            address=self.device.address if self._ble else "")
                        if controller is None:
                            raise mouseadapter.MouseSettingsError(
                                "未找到这只鼠标的配置接口。请检查连接并唤醒鼠标后重试。")
                    elif action == "apply":
                        self._apply(controller, event)
                    elif action == "resetButtons":
                        controller.reset_all_buttons()
                    elif action == "factory":
                        controller.reset_to_factory()
                    if self._closed.is_set():
                        return
                    state = self._read(controller)
                    if action == "apply" and event["stages"] != state["stages"]:
                        raise mouseadapter.MouseSettingsError("DPI 挡位回读结果与设置不一致。")
                    # A read-only result needs no persistent HID handle. Leave
                    # the interface free for battery polling and reconnection.
                    if not state["editable"]:
                        controller.close()
                        controller = None
                    if action != "retry" and state["editable"]:
                        state["notice"] = {"apply": "已应用", "factory": "已恢复出厂设置",
                                           "resetButtons": "已恢复默认按键"}[action]
                except Exception as exc:
                    if isinstance(exc, mouseadapter.MouseSleeping):
                        reason = "鼠标处于休眠状态，请移动鼠标后重试。"
                    else:
                        reason = str(exc) or "请检查连接后重试。"
                    if action != "retry":
                        reason = "未能确认写入结果，请重新读取。 " + reason
                    state = self._state("failed", reason=reason,
                                        bluetooth=self.device.connection.startswith("蓝牙") and not self._ble)
                    if controller is not None:
                        controller.close()
                        controller = None
                self.window.post(self._publish, state)
                event = self._commands.get()
        finally:
            if controller is not None:
                controller.close()

    def _read(self, controller):
        self.settings = settings = controller.get_settings()
        if not (settings.dpi or settings.polling_rate or settings.stages):
            raise mouseadapter.MouseSettingsError("未读到 DPI 和回报率。请唤醒鼠标后重试。")
        self.options = controller.function_options()
        try:
            buttons = controller.list_buttons() if not self._closed.is_set() else []
        except mouseadapter.MouseSettingsError:
            buttons = []
        self.labels = {m.button_id: function_label(m, self.options, controller.vendor)
                       for m in buttons}
        complete = settings_complete(settings, controller.vendor)
        editable = complete and not self.read_only
        return self._state(
            "ready", editable=editable, readOnly=self.read_only,
            complete=complete, stagedDpi=controller.vendor == "asus",
            dpi=settings.dpi or None, rate=settings.polling_rate or None,
            rates=settings.supported_rates, active=settings.active_stage,
            stages=[stage.dpi for stage in settings.stages],
            defaultStages=default_stages(settings, controller.vendor) if editable else (),
            minDpi=mouseconfig.MIN_DPI, maxDpi=settings.max_dpi, kerisBle=settings.keris_ble,
            buttons=[dict(id=k, name=controller.button_name(k), label=v)
                     for k, v in self.labels.items()], options=list(self.options))

    def _apply(self, controller, event):
        # Validate the entire draft against what this handle reported before
        # the first write. Never accept a PID, raw command or code from JS.
        settings = self.settings
        rate, dpi = event.get("rate"), event.get("dpi")
        stages, active = event.get("stages"), event.get("active")
        choices = event.get("buttons")
        rog = controller.vendor == "asus"

        def valid(value):
            return (type(value) is int and mouseconfig.MIN_DPI <= value <= settings.max_dpi
                    and (not rog or value % 50 == 0))

        if (type(rate) is not int or rate not in settings.supported_rates
                or not isinstance(stages, list) or len(stages) != len(settings.stages)
                or not all(valid(value) for value in stages)
                or type(active) is not int or not -1 <= active < max(1, len(stages))
                or (rog and active != settings.active_stage)
                or (not rog and not valid(dpi))
                or not isinstance(choices, list) or len(choices) != len(self.labels)):
            raise ValueError("请检查 DPI、挡位和回报率。")
        changes = []
        for (key, old), label in zip(self.labels.items(), choices):
            if label != old:
                if settings.keris_ble and key == 0x01F0:
                    raise ValueError("蓝牙模式保留左键。")
                if not isinstance(label, str) or label not in self.options:
                    raise ValueError("请选择有效的按键功能。")
                changes.append((key, self.options[label]))
        changed = stages != [stage.dpi for stage in settings.stages] or active != settings.active_stage
        if changed and not rog and active < 0:
            raise ValueError("请选择起始挡位。")
        new_dpi = dpi if not rog and (changed or dpi != settings.dpi) else None
        new_rate = rate if rate != settings.polling_rate else None
        if changed or new_dpi or new_rate:
            controller.apply_settings(dpi=new_dpi, polling_rate=new_rate,
                                      stages=[settings.stage(n) for n in stages] if changed else [],
                                      active_stage=active)
        for key, option in changes:
            controller.set_button(key, *option)
