# Hyphae - run, test, install and pack the apps.
# Type "make" to see the targets. Works with GNU make (Linux, macOS) and with the make of FreeBSD and
# OpenBSD. On Windows use the installer (README, section "Install on Windows").
#
# Change a setting on the command line, for example:  make install PREFIX=/usr/local

PYTHON ?= python3
PREFIX ?= $(HOME)/.local
VENV   = .venv
VPY    = $(VENV)/bin/python
BUILDV = build/venv
BPY    = $(BUILDV)/bin/python

.PHONY: help setup run check icons install uninstall status package dist clean

help:
	@echo "Hyphae - apps for Hyphanet"
	@echo ""
	@echo "Try it in this folder"
	@echo "  make setup        make .venv with the packages Hyphae needs"
	@echo "  make run          start the menu from this folder"
	@echo "  make check        compile everything and run the tests"
	@echo ""
	@echo "Install (into $(PREFIX); your data in ~/.config/hyphae is never touched)"
	@echo "  make install      the menu, a command and a desktop entry with its icon for every app"
	@echo "  make uninstall    remove them again"
	@echo "  make status       what is installed"
	@echo ""
	@echo "Pack for other people"
	@echo "  make package      one program with its own Python, for this system (dist/)"
	@echo "  make dist         a wheel and a source archive (dist/)"
	@echo "  make icons        draw the icons again (only after changing tools/make_icons.py)"
	@echo "  make clean        remove .venv, build/ and dist/"

$(VPY):
	@$(PYTHON) -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 12))' || \
	  { echo "Python 3.12 or newer with Tk (tkinter) is needed: see the README, section Install"; exit 1; }
	@$(PYTHON) -m venv $(VENV)
	@$(VPY) -m pip install --quiet --disable-pip-version-check --upgrade pip
	@$(VPY) -m pip install --quiet --disable-pip-version-check -r requirements.txt
	@echo "Made $(VENV) with the packages of requirements.txt"

setup: $(VPY)

run: $(VPY)
	@$(VPY) -m Hyphae

check: $(VPY)
	@$(VPY) -m compileall -q Fcp Hyphae Hradio Hsite Htube Hmovie Hchat Hsocial Hchannel Hdrive tools tests
	@$(VPY) -m unittest discover -s tests -t .

icons: $(VPY)
	@$(VPY) -m pip install --quiet --disable-pip-version-check pillow
	@$(VPY) tools/make_icons.py

install:
	@$(PYTHON) tools/install.py install --prefix "$(PREFIX)"

uninstall:
	@$(PYTHON) tools/install.py uninstall --prefix "$(PREFIX)"

status:
	@$(PYTHON) tools/install.py status --prefix "$(PREFIX)"

$(BPY):
	@$(PYTHON) -m venv $(BUILDV)
	@$(BPY) -m pip install --quiet --disable-pip-version-check --upgrade pip
	@$(BPY) -m pip install --quiet --disable-pip-version-check -r requirements.txt pyinstaller build

package: $(BPY)
	@$(BPY) tools/package.py

dist: $(BPY)
	@$(BPY) -m build --outdir dist . >/dev/null 2>&1
	@ls dist/*.whl dist/*.tar.gz | grep -E -v -- '-(linux|freebsd|openbsd)-'

clean:
	@rm -rf $(VENV) build dist *.egg-info
	@find . -name __pycache__ -type d -prune -exec rm -rf {} +
	@echo "Removed .venv, build/, dist/ and the Python caches"
