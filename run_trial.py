"""Run the standalone BatteryTray trial without registering or updating it."""

from batterytray import config, singleton
from batterytray.dpi import set_dpi_aware


def main():
    set_dpi_aware()
    # Set the process identity before importing TrayApp and the dialogs.
    config.APP_DIR_NAME = "BatteryTrayTrial"
    singleton.MUTEX_NAME = r"Local\BatteryTrayTrial-single-instance"
    singleton.SHOW_EVENT_NAME = r"Local\BatteryTrayTrial-show-window"

    from batterytray.trial.app import TrialApp
    from batterytray.trial.settings import DesktopConfig

    TrialApp(DesktopConfig.load()).run()


if __name__ == "__main__":
    main()
