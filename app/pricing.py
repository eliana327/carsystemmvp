def precio_final(base, costo, tipo, margen_min, desc_taller=0.0, oferta_pct=0.0, oferta_activa=False):
    """Regla de precio. Nunca baja de costo * (1 + margen_min)."""
    p = base
    if tipo == "taller":
        p *= 1 - desc_taller
    if oferta_activa:
        p *= 1 - oferta_pct
    return round(max(p, costo * (1 + margen_min)), 2)
