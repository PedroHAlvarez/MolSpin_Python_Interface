import unittest

import numpy as np

from MolSpinPy.objects.Actions import PowderAverage
from MolSpinPy.objects.ActionVariable import DictionaryBoundVariable
from MolSpinPy.objects.spin_system import SpinSystem
from MolSpinPy.runtime import ActionManager, Project, ProjectLoader, ProjectMetadata


class ProjectTests(unittest.TestCase):
    def test_add_spin_system_populates_empty_base_dict_without_placeholder(self):
        project = Project("empty")
        spin_system = SpinSystem("GS")

        project.add_spin_system(spin_system)

        self.assertEqual(list(project.MSDdict["spinsystems"]), ["GS"])
        self.assertEqual(project.MSDdict["spinsystems"]["GS"]["properties"], {})

    def test_powder_average_actions_use_and_restore_maths_types(self):
        model = {
            "spinsystems": {
                "GS": {
                    "spins": {
                        "electrons": {
                            "e1": {
                                "tensor": 'anisotropic("1.0 2.0 3.0")',
                                "type": "electron",
                            }
                        }
                    },
                    "interactions": {
                        "hf": {
                            "type": "hyperfine",
                            "tensor": 'matrix("1 0 0; 0 2 0; 0 0 3")',
                        },
                        "strain": {
                            "type": "strain",
                            "e": '"1 2 3 4 5 6"',
                        },
                        "ac": {
                            "type": "strain",
                            "e": '"1 2 3 4 5 6"',
                            "tensortype": "broadband",
                        },
                    },
                }
            }
        }
        powder = PowderAverage(model, n_steps=2, mode="molecule", seed=7)

        self.assertIn("spinsystems.GS.spins.electrons.e1.tensor", powder.path_transforms)
        self.assertIn("spinsystems.GS.interactions.hf.tensor", powder.path_transforms)
        self.assertIn("spinsystems.GS.interactions.strain.e", powder.path_transforms)
        self.assertNotIn("spinsystems.GS.interactions.ac.e", powder.path_transforms)

        manager = ActionManager(registry={})
        powder.add_to_manager(manager)
        for step in range(2):
            manager.run(step)

        for path in powder.path_transforms:
            self.assertTrue(DictionaryBoundVariable(model, path).test_create(model, path))

        spin_tensor = DictionaryBoundVariable(
            model, "spinsystems.GS.spins.electrons.e1.tensor"
        ).value
        self.assertEqual(np.asarray(spin_tensor.values).shape, (3, 3))
        self.assertIsInstance(
            model["spinsystems"]["GS"]["spins"]["electrons"]["e1"]["tensor"],
            type(spin_tensor),
        )
        self.assertTrue(
            model["spinsystems"]["GS"]["spins"]["electrons"]["e1"][
                "tensor"
            ].render_to_string().startswith("matrix(")
        )

        metadata = ProjectMetadata(
            "powder-metadata",
            Project("powder-metadata")._template,
            model,
            manager=manager,
        ).as_dict()
        restored = ProjectLoader(
            metadata, allow_code=True, allow_modules=True
        ).build()
        restored.manager.run(0)
        self.assertTrue(
            restored.MSDdict["spinsystems"]["GS"]["spins"]["electrons"]["e1"][
                "tensor"
            ].render_to_string().startswith("matrix(")
        )

    def test_powder_average_field_actions_serialize_vectors(self):
        model = {
            "spinsystems": {
                "GS": {
                    "interactions": {
                        "zeeman": {
                            "type": "singlespin",
                            "field": '"0 0 1"',
                        },
                        "pulse": {
                            "type": "pulse",
                            "field": '"0 1 0"',
                        },
                    }
                }
            }
        }
        powder = PowderAverage(model, n_steps=1, mode="field", seed=5)
        manager = ActionManager(registry={})
        powder.add_to_manager(manager)

        manager.run(0)

        self.assertEqual(
            set(powder.path_transforms),
            {"spinsystems.GS.interactions.zeeman.field"},
        )
        field = model["spinsystems"]["GS"]["interactions"]["zeeman"]["field"]
        self.assertIsInstance(field, str)
        self.assertEqual(np.fromstring(field, sep=" ").shape, (3,))
        self.assertEqual(model["spinsystems"]["GS"]["interactions"]["pulse"]["field"], '"0 1 0"')


if __name__ == "__main__":
    unittest.main()
