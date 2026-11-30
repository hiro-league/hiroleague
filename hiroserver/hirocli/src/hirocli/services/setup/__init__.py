"""Setup (Onboarding, phase 3): one item shape for the core and every app (the SDK's ``SetupItem``).

- ``core_items``: the core's own items, read from what is stored, and filling one;
- ``key_check``: an AI key checked with its provider's list of models before it is saved;
- ``apps``: asking each connected app for its items (``extension.setup``) and filling one (``extension.setup_save``).

The setup tools (tools/setup_items.py) put them together for ``hiro setup`` and the admin.
"""
