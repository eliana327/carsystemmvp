import os, tempfile, sqlite3
os.environ.update(CARSYSTEM_DB=tempfile.mktemp(suffix=".db"), PASS_CLIENTE="c", PASS_ASESOR="a", PASS_GERENCIA="g")
import pytest
from fastapi.testclient import TestClient
from app.main import app, db
from app.pricing import precio_final

B, C, M = 100000, 70000, 0.15  # piso = 80500 (datos de PRUEBA, no del caso)
def test_precio_particular(): assert precio_final(B, C, "particular", M) == 100000
def test_precio_taller(): assert precio_final(B, C, "taller", M, desc_taller=0.05) == 95000
def test_precio_taller_con_oferta(): assert precio_final(B, C, "taller", M, 0.05, 0.10, True) == 85500
def test_oferta_agresiva_no_baja_del_margen(): assert precio_final(B, C, "particular", M, oferta_pct=0.30, oferta_activa=True) == 80500
def test_base_bajo_piso(): assert precio_final(75000, C, "particular", M) == 80500

@pytest.fixture(scope="module")
def cli():
    with TestClient(app) as c:
        k = db(); k.execute("INSERT INTO referencias VALUES('T-1','Con stock','X','L',2020,100000,70000,5,2)")
        k.execute("INSERT INTO referencias VALUES('T-0','Sin stock','X','L',2020,100000,70000,0,2)"); k.commit(); k.close()
        yield c

def tok(cli, u, p): return {"Authorization": "Bearer " + cli.post("/api/login", json={"usuario": u, "clave": p}).json()["token"]}
COT = dict(sku="T-1", tipo_cliente="particular", canal="WhatsApp", autoriza=True)

def test_sin_login(cli): assert cli.get("/api/referencias").status_code == 401
def test_cliente_no_ve_costo(cli): assert "costo" not in cli.get("/api/referencias", headers=tok(cli, "cliente", "c")).json()[0]
def test_con_stock_precio_automatico(cli):
    r = cli.post("/api/cotizar", json=COT, headers=tok(cli, "cliente", "c")).json()
    assert r["estado"] == "auto" and r["precio"] >= 80500 and r["vigencia"]
def test_sin_autorizacion_rechazada(cli): assert cli.post("/api/cotizar", json={**COT, "autoriza": False}, headers=tok(cli, "cliente", "c")).status_code == 422
def test_sin_stock_va_a_bandeja_sin_precio(cli):
    r = cli.post("/api/cotizar", json={**COT, "sku": "T-0"}, headers=tok(cli, "cliente", "c")).json()
    assert r["estado"] == "pendiente" and "precio" not in r
    b = cli.get("/api/bandeja", headers=tok(cli, "asesor", "a")).json()
    assert b and "$" not in b[0]["borrador"]
def test_cliente_no_cambia_precio(cli): assert cli.put("/api/referencias/T-1/precio", json={"precio": 90000}, headers=tok(cli, "cliente", "c")).status_code == 403
def test_gerencia_no_baja_del_margen(cli): assert cli.put("/api/referencias/T-1/precio", json={"precio": 70000}, headers=tok(cli, "gerencia", "g")).status_code == 422
def test_cierre_perdida_exige_motivo(cli):
    i = cli.post("/api/cotizar", json={**COT, "sku": "T-0"}, headers=tok(cli, "cliente", "c")).json()["id"]
    assert cli.post(f"/api/cotizaciones/{i}/cierre", json={"resultado": "perdida"}, headers=tok(cli, "asesor", "a")).status_code == 422
def test_ganada_descuenta_stock(cli):
    h = tok(cli, "asesor", "a"); i = cli.post("/api/cotizar", json=COT, headers=h).json()["id"]
    s = lambda: [r for r in cli.get("/api/referencias", headers=h).json() if r["sku"] == "T-1"][0]["stock"]
    s0 = s()
    assert cli.post(f"/api/cotizaciones/{i}/cierre", json={"resultado": "ganada"}, headers=h).status_code == 200
    assert s() == s0 - 1
def test_restriccion_de_la_base_sin_pasar_por_la_api(cli):
    k = db()
    with pytest.raises(sqlite3.IntegrityError): k.execute("UPDATE referencias SET stock=-1 WHERE sku='T-1'")
def test_reporte(cli): assert "mediana_respuesta_min" in cli.get("/api/reporte", headers=tok(cli, "gerencia", "g")).json()
def test_busqueda_con_anio_vacio(cli): assert cli.get("/api/referencias?marca=&linea=&anio=", headers=tok(cli, "cliente", "c")).status_code == 200
