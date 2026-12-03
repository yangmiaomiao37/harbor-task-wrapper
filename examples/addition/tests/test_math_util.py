import unittest
from math_util import add


class AdditionTests(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)
