#!/usr/bin/env python3
"""Проверки check_dates.py и export_gedcom.py на выдуманной семье.

  python3 tools/test_tools.py
"""
import unittest

from check_dates import check
from export_gedcom import export


def person(birth, death="", living="deceased", status="семья"):
    return {"preferred_label": "Пример", "birth_estimate": birth, "death_estimate": death, "living_status": living,
            "candidate_status": status, "places": "", "source_artifact_ids": "A-1"}


def data(**persons):
    tables = {"person-register": {k.replace("_", "-"): v for k, v in persons.items()},
              "relationship-register": {"R-1": {"relationship_id": "R-1", "relationship_type": "parent", "person_a_id": "P-1",
                                                "person_b_id": "P-2", "status": "single-source", "supporting_artifact_ids": "A-1"}},
              "artifact-register": {"A-1": {"archival_reference": "", "originality": "testimony"}}}
    names = {"P-1": ("Фёдор Ильич", "м"), "P-2": ("Нина Фёдоровна", "ж")}
    notes = {"people": {i: {"name": n, "surname": "Примерова", "sex": s} for i, (n, s) in names.items()},
             "sources": {"A-1": "Рассказ про Нину Фёдоровну"}}
    return tables, notes


class Tools(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(check(*data(P_1=person("1900", "1970"), P_2=person("1925", "2000")), []), [])
        young = check(*data(P_1=person("1900", "1970"), P_2=person("1910")), [])
        self.assertTrue(any("10 лет при рождении" in x for x in young), young)
        dead = check(*data(P_1=person("1900", "1930"), P_2=person("1935")), [])
        self.assertTrue(any("смерть в 1930" in x for x in dead), dead)

    def test_gedcom_hides_living(self):
        text, stats = export(*data(P_1=person("16.01.1900 ст. ст.", "около 1970"), P_2=person("05.05.1990", "жив", "living")))
        self.assertEqual(stats["hidden"], 1)
        self.assertIn("2 DATE @#DJULIAN@ 16 JAN 1900", text)
        self.assertIn("2 DATE ABT 1970", text)
        for secret in ("Нин", "1990"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
