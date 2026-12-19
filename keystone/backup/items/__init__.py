from .appdata import AllApps
from .browsers import Browsers
from .devenv import GitSsh, Shell
from .drivers import Drivers
from .editors import Editors
from .more import (Downloads, GameSaves, HostsFile, JetBrains, Obs, RemoteTools, StartupApps,
                   UserFolders, Wallpaper, WindowsApps, WindowsSettings)
from .extra import AppConfigs, CloudCli, CustomPaths, Gpg, Terminals, Thunderbird
from .system import ActiveTweaks, Apps, Desktop, EnvVars, Fonts
from .wifi import Wifi
from .winextra import NetworkSettings, PowerPlan, ScheduledTasks, Taskbar

ITEMS = [Apps(), AllApps(), Browsers(), Wifi(), Drivers(), Editors(), JetBrains(), GitSsh(), RemoteTools(), Shell(), EnvVars(),
         WindowsSettings(), Taskbar(), Wallpaper(), PowerPlan(), NetworkSettings(), StartupApps(), ScheduledTasks(),
         WindowsApps(), Desktop(), Fonts(), GameSaves(), Obs(),
         HostsFile(), Terminals(), AppConfigs(), CloudCli(), Gpg(), Thunderbird(), CustomPaths(),
         ActiveTweaks(), UserFolders(), Downloads()]
BY_ID = {i.id: i for i in ITEMS}
