# -*- coding: utf-8 -*-
"""Двойной щелчок запускает окно настроек без консоли (Python связывает .pyw с pythonw)."""
import os
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gui import main

main()
