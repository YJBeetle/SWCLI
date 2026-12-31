"""Offline contract for local sketch dimensions in assembly equations."""
import math
import unittest
from unittest.mock import Mock

from swcli.equation_expression import evaluate, parse_name


NAME = "3M_L"
EXPRESSION = '"3M_L" = "AB@同步带草图" + Pi / 360 * ("A@同步带草图" * "Alpha@同步带草图")'
DIMENSIONS = {
    "AB@同步带草图": (50., "length"),
    "A@同步带草图": (30., "length"),
    "Alpha@同步带草图": (90., "angle"),
}


class EquationExpression(unittest.TestCase):
    def test_belt_equation_with_exact_native_lookup_names(self):
        resolver = Mock(side_effect=DIMENSIONS.__getitem__)
        value = evaluate(NAME, EXPRESSION, resolver)
        self.assertIs(type(value), float)
        self.assertAlmostEqual(value, 50 + math.pi/360*30*90)
        self.assertEqual([item.args[0] for item in resolver.call_args_list], list(DIMENSIONS))

    def test_precedence_unary_decimal_literals_and_repeat_lookup(self):
        resolver = Mock(side_effect=DIMENSIONS.__getitem__)
        expression = '"3M_L" = -(-"AB@同步带草图") * (8 / 4 / 2 + .5e+0) + ("AB@同步带草图" / 2.)'
        self.assertAlmostEqual(evaluate(NAME, expression, resolver), 100.)
        resolver.assert_called_once_with("AB@同步带草图")

    def test_explicit_pi_angle_factor_in_equivalent_groupings(self):
        terms = (
            'Pi / 360 * "A@同步带草图" * "Alpha@同步带草图"',
            '"A@同步带草图" * ("Alpha@同步带草图" * Pi / 360)',
            '"A@同步带草图" * "Alpha@同步带草图" * Pi / 360',
            '("A@同步带草图" / 360) * (Pi * "Alpha@同步带草图")',
        )
        for term in terms:
            with self.subTest(term=term):
                self.assertAlmostEqual(evaluate(NAME, '"3M_L" = '+term, DIMENSIONS.__getitem__), math.pi*7.5)

    def test_like_unit_ratios_can_scale_a_length(self):
        expression = '"3M_L" = ("AB@同步带草图" / "A@同步带草图") * "A@同步带草图"'
        self.assertEqual(evaluate(NAME, expression, DIMENSIONS.__getitem__), 50.)

    def test_parse_name_preserves_unicode_and_only_extracts_a_valid_left_side(self):
        self.assertEqual(parse_name('\t  "同步带 Length-3 _A"  =  1mm\t'), "同步带 Length-3 _A")
        for expression in ('"bad@sketch" = 1', '" spaced" = 1', '"x\\y" = 1', '"" = 1',
                           '"x" == 1', '"x" = ', '"x"\n=1', 'x = 2'):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                parse_name(expression)

    def test_wrong_name_or_nonlocal_dimensions_fail_before_callback(self):
        resolver = Mock()
        with self.assertRaisesRegex(ValueError, "left-hand"):
            evaluate("3m_l", EXPRESSION, resolver)
        for value in ('"3M_L"', '"global"', '"D@Sketch@Assembly"', '"D@Other.SLDPRT"',
                      '"D@C:/item"', '"D@Sketch<1>"', '"D#object@Sketch"', '"D@"',
                      '"@Sketch"', '"D @Sketch"', '"D@Sketch\u202e"'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                evaluate(NAME, '"3M_L" = '+value, resolver)
        resolver.assert_not_called()

    def test_injection_and_unsupported_syntax_fail_before_callback(self):
        resolver = Mock()
        valid = '"3M_L" = "AB@同步带草图"'
        for tail in ('; 1', ' = 2', '+ other', ' + 1 mm', ' + 2deg', '\n + 1', ' # comment',
                     ' * 2 ** 3', ' // 2', '[0]', '.value', '(1)', ' + __import__("os")',
                     ' + [1, 2]', ' + \'a\'', '\x00', ' + Pi.attr', '"A@同步带草图"'):
            with self.subTest(tail=tail), self.assertRaises(ValueError):
                evaluate(NAME, valid+tail, resolver)
        resolver.assert_not_called()

    def test_invalid_units_and_numeric_results(self):
        for value in ('"AB@同步带草图" + "Alpha@同步带草图"', '"AB@同步带草图" + 1', '"Alpha@同步带草图"',
                      '"A@同步带草图" * "AB@同步带草图"', '"A@同步带草图" / "Alpha@同步带草图"',
                      '"A@同步带草图" * "Alpha@同步带草图"', '"A@同步带草图" * "Alpha@同步带草图" * Pi / Pi',
                      '"A@同步带草图" / (2-2)', '"A@同步带草图" * 1e309', '"A@同步带草图" * 1e-999',
                      '"A@同步带草图" * (1e12*1e12)', '2+3'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                evaluate(NAME, '"3M_L" = '+value, DIMENSIONS.__getitem__)

    def test_resolver_requires_finite_typed_length_or_angle(self):
        valid = '"3M_L" = "D1@草图"'
        for data in ((True, "length"), (math.nan, "length"), (math.inf, "length"), (1e30, "length"),
                     (4., "radians"), ("4", "length"), (4.,), [4., "length"], None):
            with self.subTest(data=data), self.assertRaises(ValueError):
                evaluate(NAME, valid, lambda _: data)
        with self.assertRaisesRegex(ValueError, "unresolved local sketch dimension"):
            evaluate(NAME, valid, {}.__getitem__)

    def test_cycle_and_resolver_error_do_not_affect_the_next_evaluation(self):
        formula = '"3M_L" = "D1@草图"'

        def linked(_):
            other = '"other" = "D2@草图"'
            return evaluate("other", other, lambda _: (evaluate(NAME, formula, linked), "length")), "length"

        with self.assertRaisesRegex(ValueError, "cyclic"):
            evaluate(NAME, formula, linked)
        self.assertEqual(evaluate(NAME, formula, lambda _: (42., "length")), 42.)

    def test_complexity_is_bounded_before_dimension_lookup(self):
        resolver = Mock()
        for rhs in ('('*17+'"D1@草图"'+')'*17, '"D1@草图"'+'+1'*64, '9'*1024, '+'*17+'"D1@草图"'):
            with self.subTest(rhs=rhs[:25]), self.assertRaisesRegex(ValueError, "limit|oversized"):
                evaluate(NAME, '"3M_L" = '+rhs, resolver)
        resolver.assert_not_called()
