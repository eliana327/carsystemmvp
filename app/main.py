from typing import Optional
import os, re, csv, json, hashlib, secrets, sqlite3, statistics, urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Depends, Header, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .pricing import precio_final

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
DB = os.environ.get("CARSYSTEM_DB", str(ROOT / "carsystem.db"))
CANALES = ["WhatsApp", "Teléfono", "Instagram", "Mostrador", "Facebook", "Correo"]
REGLAS = {"margen_min": 0.15, "desc_taller": 0.05, "oferta_pct": 0.10, "oferta_hasta": "2026-12-31", "vigencia_dias": 3}  # EJEMPLO: E-Commerce los define
SCHEMA = """
CREATE TABLE IF NOT EXISTS referencias(sku TEXT PRIMARY KEY, nombre TEXT NOT NULL, marca TEXT, linea TEXT, anio INTEGER,
 precio REAL NOT NULL CHECK(precio>0), costo REAL NOT NULL CHECK(costo>0),
 stock INTEGER NOT NULL DEFAULT 0 CHECK(stock>=0), stock_min INTEGER NOT NULL DEFAULT 0, CHECK(precio>costo));
CREATE TABLE IF NOT EXISTS clientes(id TEXT PRIMARY KEY, tipo TEXT CHECK(tipo IS NULL OR tipo IN('taller','particular')),
 autoriza TEXT NOT NULL CHECK(autoriza IN('Sí','No registrado','No')), baja INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS campanas(codigo TEXT PRIMARY KEY, nombre TEXT NOT NULL, inversion REAL NOT NULL CHECK(inversion>=0), ventas REAL NOT NULL CHECK(ventas>=0));
CREATE TABLE IF NOT EXISTS cotizaciones(id INTEGER PRIMARY KEY, sku TEXT NOT NULL REFERENCES referencias(sku), cliente_id TEXT,
 tipo_cliente TEXT NOT NULL CHECK(tipo_cliente IN('taller','particular')), canal TEXT NOT NULL, campana TEXT, email TEXT,
 precio REAL CHECK(precio IS NULL OR precio>0), vigencia TEXT, urgencia TEXT, borrador TEXT,
 estado TEXT NOT NULL CHECK(estado IN('auto','pendiente','ganada','perdida')), motivo TEXT,
 t_solicitud TEXT NOT NULL, t_respuesta TEXT, CHECK(estado!='perdida' OR motivo IS NOT NULL));
CREATE TABLE IF NOT EXISTS reglas(clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usuarios(nombre TEXT PRIMARY KEY, rol TEXT NOT NULL CHECK(rol IN('cliente','asesor','gerencia')), clave TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auditoria(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, usuario TEXT NOT NULL, accion TEXT NOT NULL, detalle TEXT);
CREATE TABLE IF NOT EXISTS pqr(id TEXT PRIMARY KEY, tipo TEXT, sku TEXT, venta TEXT, ant TEXT, cor TEXT);
"""

def db():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; c.execute("PRAGMA foreign_keys=ON"); return c

def q(sql, a=(), one=False, w=False):
    c = db()
    try:
        cur = c.execute(sql, a)
        if w: c.commit(); return cur.lastrowid
        return cur.fetchone() if one else cur.fetchall()
    finally: c.close()

def ahora(): return datetime.now(timezone.utc).isoformat(timespec="seconds")

def hashpw(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()

def checkpw(pw, st):
    return secrets.compare_digest(hashpw(pw, st.split("$")[0]), st)

def audit(u, accion, detalle=""):
    q("INSERT INTO auditoria(ts,usuario,accion,detalle) VALUES(?,?,?,?)", (ahora(), u["nombre"], accion, detalle), w=True)

def reglas():
    return {r["clave"]: r["valor"] for r in q("SELECT * FROM reglas")}

def init():
    c = db(); c.executescript(SCHEMA)
    for k, v in REGLAS.items(): c.execute("INSERT OR IGNORE INTO reglas VALUES(?,?)", (k, str(v)))
    for t in ("referencias", "clientes", "campanas", "pqr"):  # carga CSV solo si la tabla está vacía
        f = ROOT / "data" / f"{t}.csv"
        if f.exists() and c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0:
            for r in csv.DictReader(open(f, encoding="utf-8-sig")):
                r = {k: (v or None) for k, v in r.items()}
                c.execute(f"INSERT INTO {t}({','.join(r)}) VALUES({','.join('?'*len(r))})", list(r.values()))
    for rol in ("cliente", "asesor", "gerencia"):  # claves por entorno: nunca en el repositorio
        pw = os.environ.get(f"PASS_{rol.upper()}")
        if not pw and not c.execute("SELECT 1 FROM usuarios WHERE nombre=?", (rol,)).fetchone():
            pw = secrets.token_urlsafe(8); print(f"Usuario de prueba {rol}: {pw}")
        if pw: c.execute("INSERT OR REPLACE INTO usuarios VALUES(?,?,?)", (rol, rol, hashpw(pw)))
    c.commit(); c.close()

@asynccontextmanager
async def lifespan(app): init(); yield

app = FastAPI(title="Carsystem MVP", lifespan=lifespan)
SESS = {}

@app.exception_handler(sqlite3.IntegrityError)
async def _ie(r: Request, e):
    return JSONResponse({"detail": "La base rechazó el dato: no cumple las restricciones."}, 422)

def user(authorization: str = Header(None)):
    u = SESS.get((authorization or "").replace("Bearer ", "", 1))
    if not u: raise HTTPException(401, "Inicia sesión para continuar.")
    return u

def need(*roles):
    def dep(u=Depends(user)):
        if u["rol"] not in roles: raise HTTPException(403, "Tu rol no tiene permiso para esta acción.")
        return u
    return dep

class Login(BaseModel): usuario: str = Field(max_length=40); clave: str = Field(max_length=100)

@app.post("/api/login")
def login(b: Login):
    r = q("SELECT * FROM usuarios WHERE nombre=?", (b.usuario,), one=True)
    if not r or not checkpw(b.clave, r["clave"]): raise HTTPException(401, "Usuario o clave incorrectos.")
    t = secrets.token_urlsafe(24); SESS[t] = {"nombre": r["nombre"], "rol": r["rol"]}
    return {"token": t, "rol": r["rol"]}

@app.get("/api/referencias")
def referencias(marca: str = "", linea: str = "", anio: str = "", u=Depends(user)):
    sql, a = "SELECT * FROM referencias WHERE COALESCE(marca,'') LIKE ? AND COALESCE(linea,'') LIKE ?", [f"%{marca}%", f"%{linea}%"]
    if anio.strip().isdigit(): sql += " AND anio=?"; a.append(int(anio))
    rows = [dict(r) for r in q(sql, a)]
    if u["rol"] == "cliente":
        for r in rows: r.pop("costo"); r.pop("stock_min")
    return rows

class Precio(BaseModel): precio: float = Field(gt=0)

@app.put("/api/referencias/{sku}/precio")
def cambiar_precio(sku: str, b: Precio, u=Depends(need("gerencia"))):
    r = q("SELECT * FROM referencias WHERE sku=?", (sku,), one=True)
    if not r: raise HTTPException(404, "Referencia no encontrada.")
    piso = r["costo"] * (1 + float(reglas()["margen_min"]))
    if b.precio < piso: raise HTTPException(422, f"El precio no puede bajar del margen mínimo ({piso:.0f}).")
    q("UPDATE referencias SET precio=? WHERE sku=?", (b.precio, sku), w=True)
    audit(u, "cambio_precio", f"{sku}: {r['precio']} -> {b.precio}")
    return {"sku": sku, "precio": b.precio}

def webhook(data):  # Make: el correo sale por su escenario
    url = os.environ.get("MAKE_WEBHOOK_URL")
    if url:
        try: urllib.request.urlopen(urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"}), timeout=5)
        except Exception: pass

def clasificar(texto):
    """La IA solo clasifica y redacta; nunca fija precio ni cierra."""
    out = {"urgencia": "alta" if re.search(r"urgente|hoy|varado", texto, re.I) else "normal",
           "borrador": "Hola, estamos verificando la disponibilidad de su referencia; un asesor le confirmará precio y tiempo de entrega."}
    k = os.environ.get("GEMINI_API_KEY")
    if k:
        try:
            m = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
            p = "Redacta una respuesta breve y cordial en español a un cliente de repuestos. NO menciones precios ni cifras. Solicitud: " + texto[:500]
            rq = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                json.dumps({"contents": [{"parts": [{"text": p}]}]}).encode(), {"Content-Type": "application/json", "x-goog-api-key": k})
            t = json.load(urllib.request.urlopen(rq, timeout=10))["candidates"][0]["content"]["parts"][0]["text"]
            if not re.search(r"\$|\d{3,}", t): out["borrador"] = t.strip()  # filtro: sin precios
        except Exception: pass
    return out

class Cot(BaseModel):
    sku: str = Field(max_length=30)
    tipo_cliente: str = Field(pattern="^(taller|particular)$")
    canal: str
    autoriza: bool
    campana: Optional[str] = Field(None, max_length=30)
    email: Optional[str] = Field(None, max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    nota: str = Field("", max_length=500)

@app.post("/api/cotizar")
def cotizar(c: Cot, u=Depends(user)):
    if c.canal not in CANALES: raise HTTPException(422, "Elige un canal válido.")
    if not c.autoriza: raise HTTPException(422, "Debes autorizar el tratamiento de datos (Ley 1581) para cotizar.")
    r = q("SELECT * FROM referencias WHERE sku=?", (c.sku,), one=True)
    if not r: raise HTTPException(404, "Referencia no encontrada.")
    now, rg = ahora(), reglas()
    base = dict(sku=c.sku, tipo=c.tipo_cliente, canal=c.canal, campana=c.campana, email=c.email, t=now)
    if r["stock"] > 0:
        p = precio_final(r["precio"], r["costo"], c.tipo_cliente, float(rg["margen_min"]), float(rg["desc_taller"]),
                         float(rg["oferta_pct"]), rg["oferta_hasta"] >= now[:10])
        vig = (datetime.now(timezone.utc) + timedelta(days=int(rg["vigencia_dias"]))).date().isoformat()
        i = q("INSERT INTO cotizaciones(sku,tipo_cliente,canal,campana,email,precio,vigencia,estado,t_solicitud,t_respuesta) VALUES(?,?,?,?,?,?,?,'auto',?,?)",
              (c.sku, c.tipo_cliente, c.canal, c.campana, c.email, p, vig, now, now), w=True)
        webhook({**base, "id": i, "precio": p, "vigencia": vig})
        return {"id": i, "estado": "auto", "precio": p, "vigencia": vig}
    ia = clasificar(c.nota or r["nombre"])
    i = q("INSERT INTO cotizaciones(sku,tipo_cliente,canal,campana,email,urgencia,borrador,estado,t_solicitud) VALUES(?,?,?,?,?,?,?,'pendiente',?)",
          (c.sku, c.tipo_cliente, c.canal, c.campana, c.email, ia["urgencia"], ia["borrador"], now), w=True)
    webhook({**base, "id": i, "estado": "pendiente", "aviso": "asesor"})
    return {"id": i, "estado": "pendiente", "mensaje": "Sin existencias por ahora: un asesor te confirmará precio y entrega."}

@app.get("/api/bandeja")
def bandeja(u=Depends(need("asesor", "gerencia"))):
    return [dict(r) for r in q("SELECT * FROM cotizaciones WHERE estado='pendiente' ORDER BY urgencia='alta' DESC, t_solicitud")]

class Cierre(BaseModel):
    resultado: str = Field(pattern="^(ganada|perdida)$")
    motivo: Optional[str] = Field(None, max_length=200)
    precio: Optional[float] = Field(None, gt=0)

@app.post("/api/cotizaciones/{cid}/cierre")
def cierre(cid: int, b: Cierre, u=Depends(need("asesor", "gerencia"))):
    cot = q("SELECT * FROM cotizaciones WHERE id=?", (cid,), one=True)
    if not cot: raise HTTPException(404, "Cotización no encontrada.")
    if cot["estado"] in ("ganada", "perdida"): raise HTTPException(409, "La cotización ya está cerrada.")
    if b.resultado == "perdida" and not b.motivo: raise HTTPException(422, "Registra el motivo de la pérdida.")
    p, tr = cot["precio"] or b.precio, cot["t_respuesta"] or ahora()
    if b.resultado == "ganada":
        ref = q("SELECT * FROM referencias WHERE sku=?", (cot["sku"],), one=True)
        if p is None: raise HTTPException(422, "El asesor debe confirmar el precio.")
        if p < ref["costo"] * (1 + float(reglas()["margen_min"])): raise HTTPException(422, "Precio por debajo del margen mínimo.")
    c = db()
    try:
        with c:
            if b.resultado == "ganada": c.execute("UPDATE referencias SET stock=stock-1 WHERE sku=?", (cot["sku"],))
            c.execute("UPDATE cotizaciones SET estado=?, motivo=?, precio=?, t_respuesta=? WHERE id=?", (b.resultado, b.motivo, p, tr, cid))
    finally: c.close()
    audit(u, "cierre", f"{cid}:{b.resultado}")
    return {"id": cid, "estado": b.resultado}

LINEA_BASE = {"mediana_respuesta_h": 4, "cierre_pct": 45.8, "con_canal_pct": 76}
METAS = {"mediana_respuesta_h": 2, "cierre_pct": 45.8, "con_canal_pct": 100}

@app.get("/api/reporte")  # solo lectura; Power BI usa X-Report-Key
def reporte(authorization: str = Header(None), x_report_key: str = Header(None)):
    k = os.environ.get("REPORT_KEY")
    if not (k and x_report_key and secrets.compare_digest(k, x_report_key)): need("gerencia")(user(authorization))
    rows = q("SELECT * FROM cotizaciones"); n = len(rows)
    mins = [(datetime.fromisoformat(r["t_respuesta"]) - datetime.fromisoformat(r["t_solicitud"])).total_seconds() / 60 for r in rows if r["t_respuesta"]]
    g, p = sum(r["estado"] == "ganada" for r in rows), sum(r["estado"] == "perdida" for r in rows)
    return {"cotizaciones": n, "mediana_respuesta_min": statistics.median(mins) if mins else None,
            "automaticas_pct": round(100 * sum(r["estado"] == "auto" for r in rows) / n, 1) if n else 0,
            "cierre_pct": round(100 * g / (g + p), 1) if g + p else None,
            "con_canal_pct": round(100 * sum(bool(r["canal"]) for r in rows) / n, 1) if n else 0,
            "roas": {c["codigo"]: round(c["ventas"] / c["inversion"], 2) if c["inversion"] else None for c in q("SELECT * FROM campanas")},
            "linea_base": LINEA_BASE, "metas": METAS}

app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
