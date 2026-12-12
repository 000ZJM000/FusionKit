# -*- coding: utf-8 -*-
"""Timing Pulley Generator core library.

Modules:
    profiles.py   Belt family sizes, pitch, and profile data
    geometry.py   Nominal HTD model and general curve geometry
    sketch.py     Sketch creation through the Fusion API
    ui.py         Command dialog and parameters

The command displays numeric results. Older versions used Fusion
ImageCommandInput, which could raise "invalid argument imageFile"
and prevent the dialog from opening.
"""

__version__ = '0.8.0'
