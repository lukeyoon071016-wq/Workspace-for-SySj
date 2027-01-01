"""Trial only: run a profile with a box table of the same top surface instead of a plane."""
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transfer_v06 import experiment, simulator  # noqa: E402

PLANE = '<geom type="plane" name="table" size="1 1 .02"/>'
BOX = '<geom type="box" name="table" size="1 1 .02" pos="0 0 -.02"/>'
parse = simulator.mujoco.MjModel


class Model:
    @staticmethod
    def from_xml_string(xml):
        assert xml.count(PLANE) == 1
        return parse.from_xml_string(xml.replace(PLANE, BOX))


class Engine:
    MjModel = Model

    def __getattr__(self, name):
        return getattr(experiment.mujoco, name)


simulator.mujoco = Engine()
simulator._model = lru_cache(maxsize=32)(simulator._model.__wrapped__)
print(experiment.run(Path(sys.argv[1]), sys.argv[2])["status"])
