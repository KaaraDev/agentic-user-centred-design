"""Start the agent.

    python -m agent                    Telegram bot (TELEGRAM_BOT_TOKEN in .env)
    python -m agent --console          in the terminal, without Telegram (own state in var/console/)
    python -m agent --console --als Jonas
    python -m agent --check            check configuration and data, then exit
    python -m agent --reset            demo data of the bot back to the seed (Telegram links stay)
"""
import argparse
import sys

from .errors import ConfigError


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8')
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog='python -m agent', description='Lernender Planungsassistent (Telegram)')
    parser.add_argument('--console', action='store_true', help='im Terminal statt über Telegram')
    parser.add_argument('--als', metavar='NAME', help='mit --console: als diese Person starten')
    parser.add_argument('--check', action='store_true', help='Konfiguration und Daten prüfen')
    parser.add_argument('--reset', action='store_true', help='Demo-Daten zurücksetzen')
    args = parser.parse_args(argv)
    try:
        from .config import Config
        config = Config.from_env()
        if args.reset:
            from .store import Store
            Store().reset(keep_users=True)
            print('Demo-Daten zurückgesetzt (var/). Telegram-Verknüpfungen bleiben.')
            return 0
        if args.check:
            return check(config)
        if args.console:
            from .console import Console
            Console(config, args.als).run()
            return 0
        if not config.telegram_token:
            print('TELEGRAM_BOT_TOKEN fehlt in der .env (Token von @BotFather). Ohne Telegram: python -m agent --console',
                  file=sys.stderr)
            return 1
        from .telegram.bot import TelegramBot
        TelegramBot(config).run()
        return 0
    except ConfigError as e:
        print(f"Konfiguration: {e}", file=sys.stderr)
        return 1


def check(config) -> int:
    from .clock import Clock
    from .learning import open_candidates
    from .store import Store
    store = Store()
    clock = Clock(config.timezone, config.now)
    if store.clock_offset() is not None:
        clock.restore(store.clock_offset())
    ok = True
    print(f"Agent-Zeit:     {clock.now():%d.%m.%Y %H:%M}" + (' (Demo-Uhr)' if clock.is_shifted else ''))
    print(f"Sprachmodell:   {config.model or '–'} @ {config.base_url or '–'}"
          + ('' if config.has_model else '  ⚠ nicht vollständig: nur Befehle und Buttons'))
    print(f"Telegram:       {'Token gesetzt' if config.telegram_token else '⚠ kein TELEGRAM_BOT_TOKEN'}")
    print(f"Organisatoren:  {', '.join(map(str, sorted(config.organizer_ids))) or '⚠ keine TELEGRAM_ORGANIZER_IDS'}")
    print(f"Team:           {', '.join(p['name'] for p in store.staff())}")
    templates = ', '.join(f"{t} v{x.get('version', 1)}" for t, x in store.templates().items())
    print(f"Vorlagen:       {templates}")
    print(f"Events:         {len(store.events())}, Gelerntes: {len(store.lessons())}, "
          f"offene Lernvorschläge: {len(open_candidates(store, clock.today()))}")
    print(f"Verknüpft:      {len(store.users())} Telegram-Nutzer")
    if config.telegram_token:
        from .telegram.api import TelegramAPI, TelegramError
        try:
            me = TelegramAPI(config.telegram_token, timeout=15).get_me()
            print(f"Bot:            @{me.get('username')} erreichbar")
        except TelegramError as e:
            print(f"Bot:            ⚠ {e}")
            ok = False
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
