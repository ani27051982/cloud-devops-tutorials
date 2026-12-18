"""Regression: the emulator Config.json generated from the topology.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from sbus_lesson.topology import emulator_config


def test_emulator_config():
    golden(__file__, "Config.json", emulator_config())
