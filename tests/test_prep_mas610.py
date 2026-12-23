import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from prep.mas610 import clean_report, formula_rows, readable, type_rows


class Prep(unittest.TestCase):
    def test_formula_rows_carry_report_cell_label_and_formula(self):
        book = Workbook()
        sheet = book.active
        sheet.title = "B1(1)"
        sheet.append(["(a)", "Other assets", "=SUM(C2:C3)"])
        sheet.append([None, "Cash", 5])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "t.xlsx"
            book.save(path)
            rows = formula_rows(path).to_dict("records")
        self.assertEqual(rows, [{"report": "B1", "cell": "C1", "label": "(a)", "formula": "=SUM(C2:C3)"}])

    def test_names_are_made_readable(self):
        self.assertEqual(readable("Bk_Text_x0028_200_x0029_"), "Bk_Text(200)")
        self.assertEqual(clean_report("B2_2_I(1)"), "B2_2_I")

    def test_type_rows_list_allowed_values_and_cap_them(self):
        sheets = {"types": [{"type": "T", "base": "xs:string", "enumeration_count": 60, "pattern": "", "maxLength": "",
                             "minLength": "", "totalDigits": "", "fractionDigits": "", "length": ""}],
                  "enumerations": [{"type": "T", "value": str(i), "label": f"L{i}", "documentation": ""} for i in range(60)]}
        row = type_rows(sheets).iloc[0]
        self.assertEqual(row["allowed_value_count"], 60)
        self.assertIn("0 (L0)", row["allowed_values"])
        self.assertIn("and 20 more", row["allowed_values"])


if __name__ == "__main__":
    unittest.main()
