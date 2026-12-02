"""English and German text for AnchorLoad-specific controls."""
def isGerman():
    from PySide6.QtCore import QLocale
    from app.config.cfg import cfg

    locale = QLocale.system() if cfg.language.value == "Auto" else QLocale(cfg.language.value)
    return locale.language() == QLocale.Language.German


def ui(german, english):
    return german if isGerman() else english
