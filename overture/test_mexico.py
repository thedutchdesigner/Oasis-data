"""Checks for mexico.py. Run: python3 overture/test_mexico.py"""
import io
import os
import sys
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mexico  # noqa: E402


def place(name, code="464111", **more):
    return mexico.mexican_place({"NOM_ESTAB": name, "CODIGO_ACT": code, "TIPOUNIECO": "Fijo", **more})


class Mexico(unittest.TestCase):
    def test_pharmacies(self):
        found = place("FARMACIA DE LA PAZ", NOM_VIAL="MIGUEL HIDALGO", NUMERO_EXT="539", LOCALIDAD="Salvatierra", RAZ_SOCIAL="JUAN PEREZ", TELEFONO="555")
        self.assertEqual(found, ("pharmacy", "Farmacia de la Paz", {"amenity": "pharmacy", "description": "Miguel Hidalgo 539, Salvatierra"}))
        self.assertEqual(place("FARMACIA SIN NOMBRE")[1], "")
        for name in ("FARMACIA VETERINARIA LUNA", "OFICINAS ADMINISTRATIVAS DE COMIALEX", "BODEGA FARMACIAS GUADALAJARA", "CLUB DE NUTRICION"):
            self.assertIsNone(place(name))
        self.assertIsNone(place("FARMACIA LUNA", TIPOUNIECO="Semifijo"))
        self.assertIsNone(place("FARMACIA LUNA", "722515"))

    def test_libraries_for_everyone(self):
        self.assertEqual(place("BIBLIOTECA PUBLICA MUNICIPAL", "519212")[0], "library")
        for name in ("BIBLIOTECA ESCOLAR", "BIBLIOTECA CENTRAL UNIVERSITARIA", "ARCHIVO GENERAL", "BIBLIOTECA DEL CONGRESO"):
            self.assertIsNone(place(name, "519212"))

    def test_reads_a_state(self):
        file = io.BytesIO()
        with zipfile.ZipFile(file, "w") as z:
            z.writestr("conjunto_de_datos/denue_inegi_01_.csv", (
                "id,nom_estab,codigo_act,tipoUniEco,latitud,longitud,localidad\n"
                "7,FARMACIA NIÑO,464111,Fijo,21.9,-102.3,León\n"
                "8,FARMACIA MAR,464111,Fijo,0,0,León\n").encode("latin-1"))
        self.assertEqual(mexico.state_places(lambda url, **_: file.getvalue(), "01"),
                         [("pharmacy", "mxdenue:7", 21.9, -102.3, "Farmacia Niño", {"amenity": "pharmacy", "description": "León"})])


if __name__ == "__main__":
    unittest.main()
