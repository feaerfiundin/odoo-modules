=============
Startup Setup
=============

Odoo 18.0 module that installs the modules of a module list (``modules.txt``) one at a
time, or in small batches, and guides the configuration of each of them.

The full guide, with the format of the list and the release tools that go with it, is in
tools/odoo_startup/README.md (../tools/odoo_startup/README.md#guided-setup-the-startup_setup-module).

Quick start
===========

1. Put ``startup_setup`` and the addons of the list in the addons path, then install
   ``startup_setup`` (it depends on ``base_setup`` only).
2. *Startup Setup > Configuration > Import a module list*: upload ``modules.txt``. The
   plan lists every module and dependency in install order; nothing is installed yet.
3. *Install the next module* (or a batch), then follow the page of the module: guide
   tasks, settings and menus to configure, *Mark as configured*.

How it works
============

* ``lib/module_list.py`` parses the file (pure Python, no Odoo import). Areas come from
  ``## area: key | Title`` lines (any case) or from a comment between two rule lines.
* ``wizard/setup_import.py`` resolves the install order: depth first, each module after
  its dependencies. A listed module keeps its own area; a dependency takes the area of
  the first listed module that needs it.
* ``models/setup_step.py`` computes the state of each step (missing, blocked, to install,
  to configure, done), installs the modules with ``button_immediate_install`` and saves
  install errors with a separate cursor, since the request is rolled back.
* ``models/setup_guide.py`` holds the guide tasks (``data/guides_*.xml``, in Italian); a
  guide opens a menu, an action or the settings.
* "Odoo module" (``is_core``) means the module is in ``odoo/addons`` or, in a source
  checkout, in the ``addons`` folder next to it.

Security
========

Only the Settings group (``base.group_system``) has access to the models and the menu.
Installing modules is an administrator task in Odoo as well.

Development
===========

Tests (Odoo, ``post_install``):

    odoo-bin -d <new database> -i startup_setup --test-tags /startup_setup --stop-after-init

The parser has its own tests, without Odoo:

    cd tools/odoo_startup && python3 -m unittest discover -s tests

Known issues
============

* The screen opened after an install is kept in one system parameter: with two
  administrators installing at the same time, one may land on the other's step or plan.
* An upgrade of the module resets the shipped guides; custom guides should go in data
  files of another module.

License
=======

AGPL-3, see LICENSE (LICENSE).
