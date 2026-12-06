"""Reviewed Windows catalog metadata shared by API, worker and guest launchers."""
from dataclasses import dataclass
from pathlib import PureWindowsPath


@dataclass(frozen=True)
class WindowsGame:
    app_id: int
    build: str
    title: str
    install_dir: str
    executable: str
    process_name: str
    publisher: str
    genre: str
    mode: str
    description: str

    @property
    def executable_path(self):
        return PureWindowsPath("G:/SteamLibrary/steamapps/common") / self.install_dir / self.executable

    @property
    def manifest_name(self):
        return f"appmanifest_{self.app_id}.acf"


_GAMES = (
    WindowsGame(
        3240220, "25971420", "GTA V Enhanced", "Grand Theft Auto V Enhanced",
        "GTA5_Enhanced.exe", "GTA5_Enhanced", "Rockstar|Take-Two",
        "Lume deschisă", "Mod poveste", "Ediția modernizată a Los Santos.",
    ),
    WindowsGame(
        271590, "24129523", "GTA V Legacy", "Grand Theft Auto V",
        "GTA5.exe", "GTA5", "Rockstar|Take-Two",
        "Lume deschisă", "Mod poveste", "Ediția clasică, compatibilă cu cerințe mai mici.",
    ),
    WindowsGame(
        1174180, "13773296", "Red Dead Redemption 2", "Red Dead Redemption 2",
        "RDR2.exe", "RDR2", "Rockstar|Take-Two",
        "Acțiune", "Single-player", "Vestul sălbatic într-o lume deschisă detaliată.",
    ),
    WindowsGame(
        990080, "26707981", "Hogwarts Legacy", "Hogwarts Legacy",
        "HogwartsLegacy.exe", "HogwartsLegacy", "Warner Bros",
        "RPG", "Single-player", "Aventură RPG în lumea Hogwarts.",
    ),
    WindowsGame(
        1091500, "26161058", "Cyberpunk 2077", "Cyberpunk 2077",
        r"bin\x64\Cyberpunk2077.exe", "Cyberpunk2077", "CD PROJEKT",
        "RPG", "Single-player", "RPG de acțiune în Night City.",
    ),
    WindowsGame(
        570, "27160998", "Dota 2", "dota 2 beta",
        r"game\bin\win64\dota2.exe", "dota2", "Valve",
        "MOBA", "Multiplayer", "Arena competitivă 5v5 cu eroi.",
    ),
    WindowsGame(
        2357570, "26464179", "Overwatch 2", "Overwatch",
        "Overwatch.exe", "Overwatch", "Blizzard",
        "Shooter", "Multiplayer", "Shooter pe echipe cu eroi.",
    ),
    WindowsGame(
        578080, "27062004", "PUBG: BATTLEGROUNDS", "PUBG",
        r"TslGame\Binaries\Win64\TslGame.exe", "TslGame", "KRAFTON",
        "Battle Royale", "Multiplayer", "Battle royale tactic cu meciuri mari.",
    ),
    WindowsGame(
        236390, "27137633", "War Thunder", "War Thunder",
        r"win64\aces.exe", "aces", "Gaijin",
        "Vehicule", "Multiplayer", "Lupte cu avioane, tancuri și nave.",
    ),
    WindowsGame(
        230410, "25757057", "Warframe", "Warframe",
        "Warframe.x64.exe", "Warframe.x64", "Digital Extremes",
        "Action RPG", "Multiplayer", "RPG de acțiune sci-fi cooperativ.",
    ),
    WindowsGame(
        730, "27045800", "Counter-Strike 2", "Counter-Strike Global Offensive",
        r"game\bin\win64\cs2.exe", "cs2", "Valve",
        "Shooter tactic", "Multiplayer", "Shooter competitiv pe echipe.",
    ),
)

GAMES = {game.app_id: game for game in _GAMES}
CATALOG_APP_IDS = frozenset(GAMES)
PUBLIC_GAME_IDS = (271590, 3240220, 1174180, 990080, 1091500, 730,
                   570, 2357570, 578080, 236390, 230410)
LEGACY_CONFIG_GAMES = frozenset((3240220, 730))
STANDARD_CATALOG_APP_IDS = CATALOG_APP_IDS - {3240220}
ADDITIONAL_CATALOG_APP_IDS = STANDARD_CATALOG_APP_IDS - {730}


def game(app_id):
    try:
        return GAMES[app_id]
    except (KeyError, TypeError):
        raise ValueError("Unsupported Windows catalog title") from None


def public_game(app_id):
    spec = game(app_id)
    return {
        "app_id": spec.app_id,
        "title": spec.title,
        "style": spec.process_name.lower(),
        "genre": spec.genre,
        "mode": spec.mode,
        "account": "Steam",
        "description": spec.description,
    }
