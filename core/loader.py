def load_handlers():
    """Load all bot modules without allowing one optional module to kill startup."""
    modules = [
        "handlers.start", "handlers.ai", "handlers.social", "handlers.economy", "handlers.premium", "handlers.utility", "handlers.gametop", "handlers.coupon",
        "handlers.admin", "handlers.ping", "handlers.broadcast",
        "management.control", "management.bans", "management.filter", "handlers.bangc",
        "management.greetings", "management.lock", "management.pin", "handlers.friends",
        "management.nightmode", "management.purge", "management.report", "management.warnings", "management.tagall",
        "handlers.cardgame", "handlers.hackgame", "handlers.ttt", "handlers.id", "handlers.quote",
        "handlers.logger", "handlers.whisper", "handlers.wordseek", "handlers.wordchain", 
        "handlers.wordgrid", "handlers.marriage", "handlers.sticker", "handlers.shop",
        "handlers.rpsgame", "handlers.mafiagame", "handlers.pixelbattle", "handlers.shadow_syndicate",
        "handlers.uno", "handlers.chess", "handlers.carrom", "handlers.ludo",
    ]
    for module_name in modules:
        try:
            __import__(module_name)
            print(f"[LOADER] loaded: {module_name}", flush=True)
        except Exception as exc:
            print(f"[LOADER] FAILED: {module_name}: {type(exc).__name__}: {exc}", flush=True)
