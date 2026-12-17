"""
Hyphae launcher.

    python -m Hyphae                 the menu: choose an app, come back to the menu
    python -m Hyphae chat            start one app directly (radio, site, tube, movie, chat, social)
    python -m Hyphae --list          the apps
    python -m Hyphae --run chat      the same as "chat" (used when everything is packed into one program)

Every app can still be started on its own, for example  python -m Hchat.Gui.ChatGui .
"""

import runpy
import sys

from .Apps import APPS, find_app


def usage():
    lines = ['usage: python -m Hyphae [app]', '', 'apps:']
    lines += ['  {0:<8}{1}   (python -m {2})'.format(app.key, app.title, app.module) for app in APPS]
    return '\n'.join(lines)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ('-h', '--help', '--list'):
        print(usage())
        return 0
    if args and args[0] == '--run':
        args = args[1:]
    if not args:
        from .Launcher import main as run_menu
        run_menu()
        return 0
    app = find_app(args[0])
    if app is None:
        print('unknown app: {0}\n\n{1}'.format(args[0], usage()), file=sys.stderr)
        return 2
    sys.argv = [app.module] + args[1:]
    runpy.run_module(app.module, run_name='__main__', alter_sys=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
