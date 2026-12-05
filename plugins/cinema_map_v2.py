"""
CinemaMap V9D — Universal Documentary Map Engine
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Terrain 9D : Specular highlight + 15× exag + multi-AO + rich color grade
Cloud V9   : Worley cellular cumulus (keep from V9)
Universal  — global, not locked to one region/topic.
"""
import logging

import sys, os, io, math, time, hashlib, struct, zlib, threading, functools
import numpy as np
# [PATCHED_SAFE_GAUSSIAN_BLUR]
from scipy.ndimage import gaussian_filter as _scipy_gaussian_filter
logger = logging.getLogger(__name__)

def _safe_blur_array(img_or_arr, radius: float) -> np.ndarray:
    arr = np.asarray(img_or_arr, dtype=np.float32)
    if arr.ndim == 2:
        return _scipy_gaussian_filter(arr, sigma=float(radius))
    elif arr.ndim == 3:
        return _scipy_gaussian_filter(arr, sigma=(float(radius), float(radius), 0.0))
    return arr

from pathlib import Path

try:
    from PIL import Image, ImageFilter, ImageDraw, ImageFont, ImageEnhance
except ImportError as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (PIL): %s", _exc)
    raise ImportError("pillow required")

try:
    import torch
    import torch.nn.functional as F
    HAS_TORCH = torch.cuda.is_available()
    DEVICE = torch.device("cuda") if HAS_TORCH else torch.device("cpu")
except ImportError as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (torch, torch.nn.functional): %s", _exc)
    HAS_TORCH = False
    DEVICE = None

# ── render.py bridge ──────────────────────────────────────────────────────────
def _get_render():
    return sys.modules.get("render") or sys.modules.get("__main__")

def register_element(name, z_index=50, schema=None):
    def decorator(fn):
        R = _get_render()
        if R and hasattr(R, "ELEMENT_REGISTRY"):
            from collections import OrderedDict
            if not isinstance(R.ELEMENT_REGISTRY, OrderedDict):
                return fn
            class _Entry:
                def __init__(self):
                    self.name    = name
                    self.z_index = z_index
                    self.schema  = schema or {}
                    self.handler = fn
            R.ELEMENT_REGISTRY[name] = _Entry()
        return fn
    return decorator

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  NOISE HELPERS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _fbm_noise_cpu(H, W, octaves=6, lacunarity=2.0, gain=0.5, seed=0):
    rng = np.random.default_rng(seed)
    out = np.zeros((H, W), dtype=np.float32)
    amp, freq = 1.0, 1.0
    for _ in range(octaves):
        nx = max(4, int(freq * 32))
        ny = max(4, int(freq * 32 * H / W))
        base = rng.random((ny, nx)).astype(np.float32)
        img = Image.fromarray((base * 255).astype(np.uint8))
        img = img.resize((W, H), Image.BICUBIC)
        out += amp * (np.asarray(img, np.float32) / 255.0)
        amp *= gain; freq *= lacunarity
    out -= out.min(); d = out.max() - out.min()
    return out / d if d > 1e-6 else out

def _worley_cpu(H, W, n_points=20, seed=0):
    rng = np.random.default_rng(seed)
    pts = rng.random((n_points, 2)).astype(np.float32)
    yy = np.linspace(0, 1, H, dtype=np.float32)
    xx = np.linspace(0, 1, W, dtype=np.float32)
    gx, gy = np.meshgrid(xx, yy)
    dy = gy[:,:,None] - pts[None,None,:,0]
    dx = gx[:,:,None] - pts[None,None,:,1]
    dist = np.sqrt(dx**2 + dy**2)
    f1 = dist.min(axis=2)
    f1 /= f1.max() + 1e-8
    return f1

def _worley_multi_octave(H, W, seed=0):
    w1 = 1.0 - _worley_cpu(H, W, n_points=8,  seed=seed)
    w2 = 1.0 - _worley_cpu(H, W, n_points=25, seed=seed+1)
    w3 = 1.0 - _worley_cpu(H, W, n_points=70, seed=seed+2)
    combined = 0.55*w1 + 0.30*w2 + 0.15*w3
    combined -= combined.min(); combined /= combined.max()+1e-8
    return combined

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  CLOUD V9 — WORLEY CUMULUS (unchanged, working well)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

_CLOUD_CACHE_V9 = {}

def _build_cumulus_sprite_v9(size=640, variant=0, sun_az=315.0):
    H = size; W = int(size * 1.6); seed_base = variant * 100
    worley = _worley_multi_octave(H, W, seed=seed_base)
    fbm    = _fbm_noise_cpu(H, W, octaves=5, gain=0.55, seed=seed_base+50)
    texture = 0.70 * worley + 0.30 * fbm
    yy = np.linspace(0.0, 1.0, H, dtype=np.float32)
    xx = np.linspace(-1.0, 1.0, W, dtype=np.float32)
    gx, gy = np.meshgrid(xx, yy)
    base_line = 0.72
    top_mask  = gy < base_line
    gy_norm   = gy / (base_line + 1e-6)
    wobble    = 0.08 * np.sin(gy * math.pi * 3.5 + variant * 1.2)
    a_half    = 0.78 + wobble
    ellipse   = (gx/(a_half+1e-6))**2 + gy_norm**2
    dome      = np.clip(1.0 - ellipse, 0, 1)**0.5 * top_mask.astype(np.float32)
    cloud_body = np.clip(dome * (0.4 + 0.6 * texture**0.9), 0, 1)
    edge_mask  = np.clip(dome * (1.0 - dome*1.2), 0, 1)
    fbm_edge   = _fbm_noise_cpu(H, W, octaves=4, gain=0.6, seed=seed_base+99)
    frayed     = np.clip(cloud_body - edge_mask*(0.5-fbm_edge)*0.6, 0, 1)
    alpha      = np.clip(frayed * np.clip(gy*3.0,0,1) * np.clip((base_line-gy)/0.12,0,1) * 1.6, 0, 1)**0.75
    sun_dx = math.cos(math.radians(sun_az-90))
    sun_dy = -math.sin(math.radians(sun_az-90))
    shadow_map = np.zeros((H,W), dtype=np.float32)
    for step in range(1, 13):
        sx = int(sun_dx*step*size/60); sy = int(sun_dy*step*size/60)
        shifted = np.roll(np.roll(frayed, sy, axis=0), sx, axis=1)
        if sy>0: shifted[:sy,:]=0
        elif sy<0: shifted[sy:,:]=0
        if sx>0: shifted[:,:sx]=0
        elif sx<0: shifted[:,sx:]=0
        shadow_map += shifted * math.exp(-step*0.25)
    shadow_map = np.clip(shadow_map*0.7, 0, 0.85)
    lit_grad = np.clip(1.0 - gy/(base_line+1e-6), 0, 1)**0.6
    r_base = 155 + 100*lit_grad; g_base = 170 + 82*lit_grad; b_base = 195 + 53*lit_grad
    sd = 1.0 - shadow_map*0.65
    r_f = np.clip(r_base*sd, 100, 255).astype(np.uint8)
    g_f = np.clip(g_base*sd, 110, 255).astype(np.uint8)
    b_f = np.clip(b_base*sd, 130, 255).astype(np.uint8)
    a_f = np.clip(alpha*255, 0, 255).astype(np.uint8)
    return Image.fromarray(np.stack([r_f,g_f,b_f,a_f], axis=2), "RGBA")

def _get_cloud_sprites_v9(n_variants=5, size=560):
    key = (n_variants, size)
    if key not in _CLOUD_CACHE_V9:
        _CLOUD_CACHE_V9[key] = [_build_cumulus_sprite_v9(size=size, variant=i, sun_az=320.0)
                                 for i in range(n_variants)]
    return _CLOUD_CACHE_V9[key]

def _composite_clouds_v9(canvas, W, H, t, params):
    n_clouds   = params.get("cloud_count", 7)
    cloud_scale= params.get("cloud_scale", 0.38)
    opacity    = params.get("cloud_opacity", 0.92)
    drift_speed= params.get("cloud_drift", 0.012)
    sprites    = _get_cloud_sprites_v9(n_variants=5, size=int(W*cloud_scale*0.65))
    slots = [
        (-0.05,0.10,0,0,1.00,0),(-0.08,0.55,0,0,0.85,5),(-0.03,0.82,0,0,0.75,-3),
        (1.05,0.08,1,0,0.90,180),(1.07,0.50,1,0,1.05,175),(1.02,0.78,1,0,0.80,182),
        (0.20,1.04,0,1,0.80,-8),(0.55,1.06,0,1,0.95,2),(0.80,1.03,0,1,0.70,6),
        (0.05,-0.02,0,0,0.65,3),(0.90,-0.03,1,0,0.60,177),
    ]
    for idx,(xf,yf,xa,ya,sm,rot) in enumerate(slots[:min(n_clouds,len(slots))]):
        sp = sprites[(idx*3+int(t*0.3))%5]
        sc = cloud_scale*sm
        sw2=int(W*sc*1.6); sh2=int(W*sc)
        sp_sc = sp.resize((sw2,sh2), Image.LANCZOS)
        dx=int(math.sin(t*drift_speed*math.pi+idx*1.7)*W*0.012)
        dy=int(math.cos(t*drift_speed*math.pi*0.7+idx*2.3)*H*0.008)
        px=int(xf*W)-(sw2 if xa else 0)+dx; py=int(yf*H)-(sh2 if ya else 0)+dy
        r,g,b,a = sp_sc.split()
        a_arr = np.array(a,dtype=np.float32)*opacity
        sp_sc = Image.merge("RGBA",(r,g,b,Image.fromarray(np.clip(a_arr,0,255).astype(np.uint8))))
        canvas.paste(sp_sc,(px,py),sp_sc)
    return canvas

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  DEM SYSTEM
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "earth"
DEM_CACHE  = ASSETS_DIR / "dem_cache"
DEM_CACHE.mkdir(parents=True, exist_ok=True)

def _lat2tile(lat,z): return int((1.0-math.log(math.tan(math.radians(lat))+1/math.cos(math.radians(lat)))/math.pi)/2.0*(2**z))
def _lon2tile(lon,z): return int((lon+180)/360*(2**z))
def _tile2lon(tx,z):  return tx/(2**z)*360-180
def _tile2lat(ty,z):
    n=math.pi-2*math.pi*ty/(2**z); return math.degrees(math.atan(math.sinh(n)))

def _make_procedural_dem(tx, ty, zoom):
    seed = tx*31337 + ty*7919 + zoom*101
    rng  = np.random.default_rng(seed%(2**31))
    H=W=256; dem=np.zeros((H,W),dtype=np.float32)
    amp,freq=3000.0,1.0
    for _ in range(6):
        n=int(freq*8)+2
        base=rng.random((n,n)).astype(np.float32)
        img=Image.fromarray((base*255).astype(np.uint8)).resize((W,H),Image.BICUBIC)
        dem += amp*(np.asarray(img,np.float32)/255.0-0.3)
        amp*=0.55; freq*=2.1
    return dem.clip(-400,8800)

def _fetch_dem_tile(tx, ty, zoom):
    path = DEM_CACHE/f"{zoom}_{tx}_{ty}.npy"
    if path.exists(): return np.load(str(path))
    urls=[f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{zoom}/{tx}/{ty}.png"]
    for url in urls:
        try:
            import urllib.request
            with urllib.request.urlopen(url,timeout=8) as r: data=r.read()
            img=Image.open(io.BytesIO(data)).convert("RGB")
            arr=np.array(img,dtype=np.float32)
            dem=(arr[:,:,0]*256+arr[:,:,1]+arr[:,:,2]/256)-32768
            np.save(str(path),dem); return dem
        except Exception as _exc:
            logger.warning("[_fetch_dem_tile] gagal mengunduh/mengambil data jaringan: %s", _exc)
            continue
    return _make_procedural_dem(tx,ty,zoom)

def _build_dem_patch(cx_lon, cy_lat, span_deg, out_W, out_H, zoom=8):
    half=span_deg*0.5
    lon0,lon1=cx_lon-half*out_W/out_H, cx_lon+half*out_W/out_H
    lat0,lat1=max(-85,cy_lat-half), min(85,cy_lat+half)
    tx0,tx1=_lon2tile(lon0,zoom),_lon2tile(lon1,zoom)
    ty0,ty1=_lat2tile(lat1,zoom),_lat2tile(lat0,zoom)
    tx0,tx1=max(0,tx0),min(2**zoom-1,tx1)
    ty0,ty1=max(0,ty0),min(2**zoom-1,ty1)
    pw,ph=(tx1-tx0+1)*256,(ty1-ty0+1)*256
    patch=np.zeros((ph,pw),dtype=np.float32)
    for iy,ty in enumerate(range(ty0,ty1+1)):
        for ix,tx in enumerate(range(tx0,tx1+1)):
            tile=_fetch_dem_tile(tx,ty,zoom)
            if tile.shape!=(256,256):
                tile=np.array(Image.fromarray(tile).resize((256,256),Image.BILINEAR))
            patch[iy*256:(iy+1)*256,ix*256:(ix+1)*256]=tile
    out=np.array(Image.fromarray(np.clip(patch+32768,0,65535).astype(np.uint16)).resize((out_W,out_H),Image.BILINEAR),dtype=np.float32)-32768
    return out, None

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  TERRAIN 9D — MAXIMUM CINEMATIC QUALITY
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

# 9D Hypsometric color ramp — rich, warm, filmic
# Format: (elev_m, (R, G, B))
BIOME_RAMP_9D = [
    (-9000, (  5,  18,  55)),   # Abyssal deep
    (-3000, ( 10,  40, 100)),   # Deep ocean
    ( -200, ( 20,  70, 145)),   # Pelagic zone
    (  -15, ( 35, 110, 185)),   # Shallow shelf
    (    0, ( 50, 145, 215)),   # Coastline water edge
    (    3, ( 75, 115,  65)),   # Tropical coastal green
    (  150, ( 65, 108,  52)),   # Lowland tropical forest
    (  450, ( 80, 118,  58)),   # Dense tropical mid-elevation
    (  850, (105, 125,  62)),   # Subtropical forest
    ( 1300, (128, 130,  72)),   # Mixed temperate
    ( 1800, (145, 128,  80)),   # Highland savanna/grassland
    ( 2400, (138, 118,  88)),   # Sub-alpine shrub
    ( 3000, (128, 108,  95)),   # Alpine rocky
    ( 3800, (148, 138, 130)),   # Bare rocky scree
    ( 4800, (175, 170, 168)),   # Permanent snow line start
    ( 6000, (210, 208, 210)),   # High snow/glacier
    ( 8900, (248, 248, 255)),   # Summit white
]

# DESERT color override (latitude-band arid zones)
DESERT_RAMP = [
    (   0, (165, 128,  75)),   # Coastal sand
    ( 300, (172, 138,  82)),   # Sandy plains
    ( 800, (158, 125,  78)),   # Rocky desert
    (1400, (148, 118,  88)),   # Hamada / reg
    (2200, (138, 115,  98)),   # Desert highlands
]

def _lerp_color(ramp, elev):
    """Interpolate color ramp at given elevation."""
    elevs  = [e for e,c in ramp]
    colors = [np.array(c,dtype=np.float32) for e,c in ramp]
    if elev <= elevs[0]:  return colors[0]
    if elev >= elevs[-1]: return colors[-1]
    for i in range(len(elevs)-1):
        if elevs[i] <= elev < elevs[i+1]:
            t = (elev-elevs[i])/(elevs[i+1]-elevs[i]+1e-6)
            return colors[i]*(1-t)+colors[i+1]*t
    return colors[-1]

def _biome_color_9d(elev_arr, cx_lon, cy_lat):
    """
    Rich 9D biome coloring with desert override for arid zones.
    Desert blend weight based on latitude proximity to Sahara/Arabian/Gobi belts.
    """
    H,W = elev_arr.shape
    rgb  = np.zeros((H,W,3), dtype=np.float32)
    elevs_b  = [e for e,c in BIOME_RAMP_9D]
    colors_b = [np.array(c,dtype=np.float32) for e,c in BIOME_RAMP_9D]
    elevs_d  = [e for e,c in DESERT_RAMP]
    colors_d = [np.array(c,dtype=np.float32) for e,c in DESERT_RAMP]

    # Desert latitude weight (0=no desert, 1=full desert)
    # Main desert belts: 15-35°N (Sahara, Arabia, Thar, Sonoran)
    #                    15-30°S (Namib, Atacama, Australian)
    abs_lat = abs(cy_lat)
    desert_weight = max(0.0, 1.0 - abs(abs_lat - 25.0) / 20.0)
    # Also weight by longitude proximity to known desert zones
    # (rough: longitudes 10W-70E, 100W-120W, 115E-125E)
    desert_lon_w  = 1.0  # always blend some desert for universal use

    for i in range(len(elevs_b)-1):
        e0,e1 = elevs_b[i], elevs_b[i+1]
        c0,c1 = colors_b[i], colors_b[i+1]
        mask  = (elev_arr >= e0) & (elev_arr < e1)
        t     = np.clip((elev_arr-e0)/(e1-e0+1e-6), 0, 1)
        for ch in range(3):
            rgb[:,:,ch] = np.where(mask, c0[ch]+t*(c1[ch]-c0[ch]), rgb[:,:,ch])

    # Top clamp
    mask_top = elev_arr >= elevs_b[-1]
    for ch in range(3):
        rgb[:,:,ch] = np.where(mask_top, colors_b[-1][ch], rgb[:,:,ch])

    # Desert override (land only: elev>0, below alpine)
    if desert_weight > 0.05:
        rgb_d = np.zeros((H,W,3), dtype=np.float32)
        for i in range(len(elevs_d)-1):
            e0,e1 = elevs_d[i], elevs_d[i+1]
            c0,c1 = colors_d[i], colors_d[i+1]
            mask  = (elev_arr >= e0) & (elev_arr < e1)
            t     = np.clip((elev_arr-e0)/(e1-e0+1e-6), 0, 1)
            for ch in range(3):
                rgb_d[:,:,ch] = np.where(mask, c0[ch]+t*(c1[ch]-c0[ch]), rgb_d[:,:,ch])
        mask_top_d = elev_arr >= elevs_d[-1]
        for ch in range(3):
            rgb_d[:,:,ch] = np.where(mask_top_d, colors_d[-1][ch], rgb_d[:,:,ch])
        # Blend: only for land below 2800m
        desert_land = np.clip((2800-elev_arr)/2800.0, 0, 1) * (elev_arr > 0).astype(np.float32)
        blend = desert_weight * 0.75 * desert_land
        for ch in range(3):
            rgb[:,:,ch] = rgb[:,:,ch]*(1-blend) + rgb_d[:,:,ch]*blend

    return np.clip(rgb, 0, 255)


def _hillshade_9d(dem, sun_alt=20.0, sun_az=315.0):
    """
    9D Multi-layer hillshade — the secret to 3D-towering mountains:
    1. Ultra-sharp fine hillshade (exag=14×) — individual ridge lines
    2. Mid-scale hillshade (exag=7×, blurred DEM) — massif shadows
    3. Broad hillshade (exag=3×, heavy blur) — regional scale
    4. Specular highlight channel (Blinn-Phong) — sun glint on faces
    """
    # Smooth DEM at two scales
    dem_img    = Image.fromarray(np.clip(dem, -500, 9000).astype(np.float32))
    dem_mid    = _safe_blur_array(dem_img, 5)
    dem_coarse = _safe_blur_array(dem_img, 20)

    az_rad  = math.radians(sun_az)
    alt_rad = math.radians(sun_alt)
    sin_alt = math.sin(alt_rad)
    cos_alt = math.cos(alt_rad)

    def _hs_raw(d, ex):
        dy, dx = np.gradient(d)
        s_ns = dy * ex
        s_ew = dx * ex
        shade = (sin_alt
                 - cos_alt * math.sin(az_rad) * s_ns
                 - cos_alt * math.cos(az_rad) * s_ew)
        return np.clip(shade, 0, 1)

    hs_fine   = _hs_raw(dem,        ex=14.0)   # ultra-sharp ridges
    hs_mid    = _hs_raw(dem_mid,    ex=7.0)    # massif form
    hs_coarse = _hs_raw(dem_coarse, ex=3.0)    # regional scale

    # Blend: 60% fine + 28% mid + 12% coarse
    hs = 0.60*hs_fine + 0.28*hs_mid + 0.12*hs_coarse

    # ── Specular highlight (Blinn-Phong) ──────────────────────────────────
    # Normal vector from gradient
    dy, dx = np.gradient(dem * 12.0)   # exag for normals
    nz = np.ones_like(dem, dtype=np.float32)
    norm = np.sqrt(dx**2 + dy**2 + nz**2) + 1e-6
    nx_n = -dx/norm; ny_n = -dy/norm; nz_n = nz/norm
    # Light direction
    lx = math.cos(alt_rad)*math.sin(az_rad)
    ly = math.cos(alt_rad)*math.cos(az_rad)
    lz = math.sin(alt_rad)
    # Diffuse
    ndotl = np.clip(nx_n*lx + ny_n*ly + nz_n*lz, 0, 1)
    # View direction (top-down with slight offset for tilt feel)
    vx,vy,vz = 0.0, -0.3, 0.95
    # Half vector
    hx,hy,hz = lx+vx, ly+vy, lz+vz
    h_norm = math.sqrt(hx**2+hy**2+hz**2)+1e-6
    hx/=h_norm; hy/=h_norm; hz/=h_norm
    ndoth = np.clip(nx_n*hx + ny_n*hy + nz_n*hz, 0, 1)
    # Specular: shininess=48 (rocky), power=48
    spec = ndoth**48
    # Only on land, only on high terrain
    land_mask = (dem > 50).astype(np.float32)
    spec *= land_mask * np.clip((dem-50)/2000.0, 0, 1)

    return hs, spec, ndotl


def _cast_shadow_9d(dem, sun_az=315.0, sun_alt=20.0, steps=32):
    """32-step cast shadow with exponential attenuation."""
    H,W  = dem.shape
    az_r = math.radians(sun_az)
    step_x = -math.sin(az_r)
    step_y =  math.cos(az_r)
    rise   = math.tan(math.radians(sun_alt))
    shadow = np.zeros((H,W), dtype=np.float32)
    stride = 3.0  # pixels per shadow step
    for s in range(1, steps+1):
        sx = int(round(step_x * s * stride))
        sy = int(round(step_y * s * stride))
        xi = np.clip(np.arange(W)+sx, 0, W-1)
        yi = np.clip(np.arange(H)+sy, 0, H-1)
        dem_ahead = dem[np.ix_(yi, xi)]
        horizon   = dem_ahead - dem - rise * s * stride * 30.0
        in_shadow = (horizon > 0).astype(np.float32)
        attenuation = math.exp(-s * 0.09)
        shadow = np.maximum(shadow, in_shadow * attenuation)
    return np.clip(shadow, 0, 1)


def _multi_scale_ao_9d(dem):
    """
    Multi-scale ambient occlusion:
    - Fine AO (σ=3): captures small valleys between ridges
    - Mid AO (σ=12): mountain valley depth
    - Broad AO (σ=35): basin-scale shadow
    Combined → extreme depth in valleys, bright on ridges.
    """
    dem_img = Image.fromarray(np.clip(dem,-500,9000).astype(np.float32))
    b3  = _safe_blur_array(dem_img, 3)
    b12 = _safe_blur_array(dem_img, 12)
    b35 = _safe_blur_array(dem_img, 35)
    # Cavity at each scale (positive=ridge, negative=valley)
    cav3  = (dem - b3)  / (np.percentile(np.abs(dem-b3),  97)+1e-6)
    cav12 = (dem - b12) / (np.percentile(np.abs(dem-b12), 97)+1e-6)
    cav35 = (dem - b35) / (np.percentile(np.abs(dem-b35), 97)+1e-6)
    # Combine: weight larger-scale more for drama
    cavity = 0.35*cav3 + 0.40*cav12 + 0.25*cav35
    # Map: -1→0.28 (deep valley dark), 0→1.0, +1→1.65 (ridge bright)
    ao = np.clip(1.0 + cavity * 0.68, 0.28, 1.65)
    return ao


def _ocean_9d(dem):
    """Rich ocean: deep abyssal blue → vivid shallow turquoise → gold coast."""
    ocean_mask = dem < 0
    depth = np.clip(-dem / 7000.0, 0, 1)
    # Deep: dark prussian blue. Shallow: vivid teal
    r = np.clip(8  + (1-depth)*45,  0, 255)
    g = np.clip(30 + (1-depth)*120, 0, 255)
    b = np.clip(80 + (1-depth)*140, 0, 255)
    # Ocean grid lines (subtle latitude/longitude)
    ocean_rgb = np.stack([r,g,b], axis=2)
    return ocean_rgb, ocean_mask


def _apply_city_lights_9d(rgb, dem, cx_lon, cy_lat, W, H):
    """
    Bright golden city lights on coastal areas and river deltas.
    Uses real-world population density proxy (coastal + river floodplains).
    """
    # City light proxy: flat land (0-50m) near coasts
    flat_coastal = np.clip((50-dem)/50.0, 0, 1) * (dem >= 0).astype(np.float32)
    # Population density proxy: exponential falloff from coast
    dist_from_sea = np.zeros_like(dem)
    sea_mask = (dem < 0).astype(np.float32)
    # Simple distance approximation: convolve sea mask
    sea_img  = Image.fromarray((sea_mask*255).astype(np.uint8))
    dist_img = sea_img.filter(ImageFilter.GaussianBlur(15))
    dist_arr = np.array(dist_img, dtype=np.float32) / 255.0
    # City probability = flat land × near coast
    city_prob = flat_coastal * dist_arr
    city_prob = np.clip(city_prob*3.5, 0, 1)**2.5
    # Golden city color
    rgb[:,:,0] = np.clip(rgb[:,:,0] + city_prob*220, 0, 255)  # R
    rgb[:,:,1] = np.clip(rgb[:,:,1] + city_prob*160, 0, 255)  # G
    rgb[:,:,2] = np.clip(rgb[:,:,2] + city_prob* 40, 0, 255)  # B
    return rgb


def _filmic_grade_9d(rgb):
    """
    Cinematic color grade matching Johnny Harris warm-film look:
    - Lift blacks to warm dark brown (not pure black)
    - Push highlights to warm creamy white
    - Saturate midtones
    - Slight teal-orange split (orange shadows, teal highlights)
    """
    arr = rgb.astype(np.float32) / 255.0

    # ── ACES-ish S-curve tone map ──
    def _aces(x):
        a,b,c,d,e = 2.51, 0.03, 2.43, 0.59, 0.14
        return np.clip((x*(a*x+b))/(x*(c*x+d)+e), 0, 1)
    arr = _aces(arr)

    # ── Warm shadow lift (teal-orange split) ──
    lum = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
    # Shadows: push to warm brown (more R, less B)
    shadows = np.clip(1.0 - lum * 2.5, 0, 1)
    arr[:, :, 0] += shadows * 0.06   # warm R in shadows
    arr[:, :, 2] -= shadows * 0.04   # reduce B in shadows
    # Highlights: slight warm cream
    highlights = np.clip(lum * 1.5 - 0.5, 0, 1)
    arr[:, :, 0] += highlights * 0.03
    arr[:, :, 1] += highlights * 0.02

    # ── Saturation boost ──
    gray = arr.mean(axis=2, keepdims=True)
    arr  = gray + (arr-gray)*1.22

    # ── Warm overall tint ──
    arr[:,:,0] = arr[:,:,0]*1.03 + 0.015  # subtle warm push
    arr[:,:,2] = arr[:,:,2]*0.96

    return np.clip(arr*255, 0, 255)


def _render_terrain_9d(dem, W, H, cx_lon, cy_lat, sun_az=315.0, sun_alt=20.0, tilt=0.0):
    """
    Full 9D terrain pipeline.
    Returns RGB float32 (H,W,3) in [0,255].
    """
    # ── 1. Base biome color ───────────────────────────────────────────────
    rgb = _biome_color_9d(dem, cx_lon, cy_lat)

    # ── 2. Ocean ─────────────────────────────────────────────────────────
    ocean_rgb, ocean_mask = _ocean_9d(dem)
    for ch in range(3):
        rgb[:,:,ch] = np.where(ocean_mask, ocean_rgb[:,:,ch], rgb[:,:,ch])

    # ── 3. Earth texture blend (if available) ────────────────────────────
    tex_path = ASSETS_DIR / "earth_color.jpg"
    if tex_path.exists():
        try:
            tex = np.array(Image.open(str(tex_path)).convert("RGB").resize((W,H),Image.LANCZOS),dtype=np.float32)
            land_m = (~ocean_mask).astype(np.float32)
            # Blend texture 35% weight on land only
            for ch in range(3):
                rgb[:,:,ch] = np.where(ocean_mask, rgb[:,:,ch],
                                       rgb[:,:,ch]*0.65 + tex[:,:,ch]*0.35)
        except Exception as _exc:
            logger.warning("[_render_terrain_9d] gagal mengakses berkas/direktori: %s", _exc)
            pass

    # ── 4. Multi-layer AO (do BEFORE hillshade to get base depth) ────────
    ao = _multi_scale_ao_9d(dem)
    for ch in range(3):
        rgb[:,:,ch] = np.clip(rgb[:,:,ch] * ao, 0, 255)

    # ── 5. 9D Hillshade + Specular ────────────────────────────────────────
    hs, spec, ndotl = _hillshade_9d(dem, sun_alt=sun_alt, sun_az=sun_az)

    # Apply hillshade with extreme contrast:
    # Dark shadowed faces → 0.12× base color (nearly black-brown)
    # Lit faces → 1.6× base color
    hs_factor = 0.12 + 1.48 * hs
    for ch in range(3):
        rgb[:,:,ch] = np.clip(rgb[:,:,ch] * hs_factor, 0, 255)

    # Specular highlight: add warm sun glint on mountain faces
    # Color: warm sunlight (255, 240, 200)
    spec_intensity = spec * 180.0
    rgb[:,:,0] = np.clip(rgb[:,:,0] + spec_intensity*1.00, 0, 255)
    rgb[:,:,1] = np.clip(rgb[:,:,1] + spec_intensity*0.94, 0, 255)
    rgb[:,:,2] = np.clip(rgb[:,:,2] + spec_intensity*0.78, 0, 255)

    # ── 6. 32-step cast shadow ────────────────────────────────────────────
    if tilt > 3:
        shadow = _cast_shadow_9d(dem, sun_az=sun_az, sun_alt=sun_alt)
        # Cast shadow darkens and adds cool blue tint (ambient sky light)
        shadow_darken = 1.0 - shadow * 0.88
        shadow_blue   = shadow * 15.0
        for ch in range(3):
            rgb[:,:,ch] = np.clip(rgb[:,:,ch] * shadow_darken, 0, 255)
        rgb[:,:,2] = np.clip(rgb[:,:,2] + shadow_blue, 0, 255)  # cool shadow

    # ── 7. Golden coastline rim ───────────────────────────────────────────
    coast_rim = np.clip(1.0 - np.abs(dem)/100.0, 0, 1)**2.5 * (np.abs(dem)<100).astype(np.float32)
    rgb[:,:,0] = np.clip(rgb[:,:,0] + coast_rim*80,  0, 255)
    rgb[:,:,1] = np.clip(rgb[:,:,1] + coast_rim*55,  0, 255)
    rgb[:,:,2] = np.clip(rgb[:,:,2] + coast_rim*10,  0, 255)

    # ── 8. City lights ────────────────────────────────────────────────────
    rgb = _apply_city_lights_9d(rgb, dem, cx_lon, cy_lat, W, H)

    # ── 9. Atmospheric haze for tilted view ───────────────────────────────
    if tilt > 10:
        haze_str  = min(0.65, tilt/90.0)
        haze_grad = np.linspace(0.0, haze_str, H, dtype=np.float32)
        # Haze color: warm atmospheric blue-orange
        hc = np.array([195, 185, 200], dtype=np.float32)
        for ch in range(3):
            rgb[:,:,ch] = rgb[:,:,ch]*(1-haze_grad[:,None]) + hc[ch]*haze_grad[:,None]

    # ── 10. Filmic grade ──────────────────────────────────────────────────
    rgb = _filmic_grade_9d(rgb)

    return np.clip(rgb, 0, 255)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  RIVERS, BORDERS, LABELS (unchanged — comprehensive global coverage)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

WORLD_RIVERS = [
    (31.6,31.2,33.0,-4.0,2.2,"Nile"),(13.5,5.8,9.1,7.5,1.6,"Congo"),
    (-16.5,14.6,-3.0,11.0,1.4,"Niger"),(121.5,31.2,90.5,32.5,1.8,"Yangtze"),
    (117.0,36.8,96.0,36.0,1.5,"Yellow"),(83.9,27.7,67.0,24.0,2.0,"Indus"),
    (88.4,22.6,92.0,25.0,1.5,"Ganges"),(100.5,20.0,94.0,29.0,1.4,"Mekong"),
    (60.6,56.9,51.0,65.0,1.3,"Ob"),(129.7,48.3,108.0,53.0,1.3,"Amur"),
    (67.0,44.0,59.0,50.0,1.2,"Amu Darya"),(30.3,48.5,8.0,48.0,1.1,"Danube"),
    (40.0,57.0,32.5,61.0,1.0,"Volga"),(-51.5,-1.5,-73.0,-16.0,2.5,"Amazon"),
    (-58.4,-34.6,-58.0,-20.0,1.8,"Parana"),(-89.1,29.2,-90.0,47.0,1.5,"Mississippi"),
    (-124.0,46.3,-111.0,44.0,1.0,"Columbia"),(143.5,-35.0,145.0,-32.0,0.9,"Murray"),
    (32.5,0.5,30.0,-2.0,0.9,"Victoria Nile"),(35.5,15.5,36.5,12.0,0.8,"Blue Nile"),
    (74.0,37.0,74.5,33.0,0.8,"Jhelum"),(84.0,28.0,85.0,27.5,0.8,"Karnali"),
    (102.0,25.0,100.0,22.0,0.8,"Irrawaddy"),
]

COUNTRY_LABELS = [
    ("RUSSIA",90.0,61.0,16),("CANADA",-96.0,60.0,14),("UNITED STATES",-100.0,38.0,14),
    ("BRAZIL",-53.0,-10.0,14),("AUSTRALIA",135.0,-26.0,13),("CHINA",103.0,35.0,13),
    ("INDIA",79.0,22.0,12),("ARGENTINA",-65.0,-34.0,11),("MEXICO",-102.0,23.0,11),
    ("INDONESIA",118.0,-2.0,11),("SAUDI ARABIA",44.0,24.0,10),("IRAN",53.0,32.0,10),
    ("EGYPT",29.5,26.0,10),("NIGERIA",8.0,9.0,10),("ETHIOPIA",40.0,9.0,10),
    ("SOUTH AFRICA",25.0,-29.0,10),("FRANCE",2.5,46.5,10),("GERMANY",10.3,51.1,10),
    ("UKRAINE",31.0,49.0,10),("TURKEY",35.0,39.0,10),("PAKISTAN",69.0,30.0,10),
    ("MYANMAR",96.0,20.0,10),("VIETNAM",107.0,16.0,10),("THAILAND",100.5,15.0,10),
    ("JAPAN",136.5,36.0,10),("CONGO",24.0,-3.0,10),("SUDAN",30.0,15.0,10),
    ("LIBYA",17.0,26.0,10),("ALGERIA",2.0,28.0,10),("MALI",-1.5,17.0,10),
    ("CHAD",18.0,15.0,10),("NIGER",8.5,17.0,10),("MOROCCO",-6.0,32.0,10),
    ("KENYA",37.5,0.5,9),("TANZANIA",34.5,-6.0,9),("SPAIN",-4.0,40.0,10),
    ("POLAND",20.0,52.0,10),("SWEDEN",15.0,62.0,10),("NORWAY",10.0,65.0,10),
    ("FINLAND",26.0,64.0,10),("COLOMBIA",-74.0,4.0,9),("VENEZUELA",-66.0,7.0,9),
    ("PERU",-75.0,-9.0,9),("BOLIVIA",-64.5,-17.0,9),("CHILE",-71.0,-35.0,9),
    ("AFGHANISTAN",66.0,33.0,9),("IRAQ",44.0,33.0,9),("SYRIA",38.5,35.0,9),
    ("JORDAN",36.5,31.0,9),("ISRAEL",34.8,31.5,8),("KAZAKHSTAN",66.0,48.0,10),
    ("UZBEKISTAN",63.0,41.0,9),("MONGOLIA",103.0,46.0,10),("NORTH KOREA",127.0,40.0,8),
    ("SOUTH KOREA",127.5,36.0,8),("PHILIPPINES",122.0,12.5,9),("MALAYSIA",109.0,3.5,9),
    ("NEW ZEALAND",172.0,-42.0,9),("UNITED KINGDOM",-2.0,54.0,9),("ITALY",12.5,42.5,9),
    ("ROMANIA",25.0,46.0,9),("GREECE",22.0,39.0,9),("PORTUGAL",-8.0,39.5,9),
    ("CZECH REP.",15.5,49.8,8),("AUSTRIA",14.5,47.5,8),("HUNGARY",19.0,47.0,8),
    ("BELARUS",28.0,53.5,9),("SERBIA",21.0,44.0,8),("BULGARIA",25.5,42.7,8),
    ("MOZAMBIQUE",35.0,-17.0,9),("ZAMBIA",27.5,-13.5,9),("ANGOLA",18.0,-11.0,9),
    ("ZIMBABWE",29.5,-20.0,9),("CAMEROON",12.0,5.0,9),("GHANA",-1.0,7.5,8),
    ("SOMALIA",46.0,6.0,9),("ERITREA",38.0,15.0,8),("YEMEN",47.5,15.5,9),
    ("OMAN",56.0,22.0,9),("UNITED ARAB EMIRATES",54.0,24.5,8),("KUWAIT",47.5,29.3,7),
    ("QATAR",51.2,25.3,7),("BANGLADESH",90.3,23.7,8),("SRI LANKA",80.7,7.8,8),
    ("LAOS",103.0,18.0,8),("CAMBODIA",104.9,12.5,8),("TAJIKISTAN",71.0,38.5,8),
    ("KYRGYZSTAN",74.5,41.5,8),("TURKMENISTAN",58.0,39.5,9),("AZERBAIJAN",47.5,40.5,8),
    ("GEORGIA",43.5,42.0,8),("ARMENIA",44.9,40.0,7),("CUBA",-79.5,22.0,8),
    ("ECUADOR",-78.0,-1.5,8),("PARAGUAY",-58.0,-23.0,8),("URUGUAY",-56.0,-33.0,8),
    ("MADAGASCAR",46.5,-20.0,9),("MALAWI",34.0,-13.5,8),("BOTSWANA",24.0,-22.0,9),
    ("NAMIBIA",18.5,-22.0,9),("GABON",11.5,-0.5,8),("BURKINA FASO",-1.5,12.0,8),
    ("GUINEA",-11.5,11.0,8),("COTE D'IVOIRE",-5.5,7.5,8),("SENEGAL",-14.5,14.0,8),
    ("NEPAL",84.0,28.1,8),("BHUTAN",90.5,27.4,7),("MONGOLIA",103.0,46.0,10),
    ("PAPUA NEW GUINEA",144.0,-6.5,9),("HAITI",-73.0,18.5,7),
]

OCEAN_LABELS = [
    ("PACIFIC OCEAN",-150.0,5.0,16),("ATLANTIC OCEAN",-30.0,10.0,15),
    ("INDIAN OCEAN",70.0,-15.0,14),("ARCTIC OCEAN",0.0,85.0,13),
    ("SOUTHERN OCEAN",0.0,-65.0,12),("MEDITERRANEAN SEA",18.0,36.0,11),
    ("CARIBBEAN SEA",-75.0,15.0,11),("SOUTH CHINA SEA",113.0,12.0,11),
    ("BERING SEA",-170.0,60.0,10),("GULF OF MEXICO",-92.0,24.0,10),
    ("RED SEA",38.0,21.5,9),("PERSIAN GULF",51.5,26.0,9),
    ("NORTH SEA",3.5,56.5,9),("ARABIAN SEA",64.0,18.0,10),
    ("BAY OF BENGAL",88.0,14.0,10),("BLACK SEA",32.0,43.0,9),
    ("CASPIAN SEA",51.0,41.5,9),("GULF OF GUINEA",0.0,2.0,9),
]

def _ll2px(lon, lat, cx_lon, cy_lat, span_deg, W, H):
    aspect   = W/H
    half_lon = span_deg*aspect*0.5
    px = (lon-(cx_lon-half_lon))/(2*half_lon)*W
    def merc(la): return math.log(math.tan(math.pi/4+math.radians(la)/2))
    cy_m = merc(cy_lat)
    lat_m= merc(max(-85,min(85,lat)))
    py   = H*0.5 - (lat_m-cy_m)/(span_deg*math.pi/180)*H
    return int(px), int(py)

def _draw_rivers(draw, cx_lon, cy_lat, span_deg, W, H):
    aspect=W/H; half_lon=span_deg*aspect*0.5; half_lat=span_deg*0.5
    lon0,lon1=cx_lon-half_lon, cx_lon+half_lon
    lat0,lat1=cy_lat-half_lat, cy_lat+half_lat
    for (rlon0,rlat0,rlon1,rlat1,rw,rname) in WORLD_RIVERS:
        in_view = not(rlon1<lon0-5 or rlon0>lon1+5 or rlat1<lat0-5 or rlat0>lat1+5)
        if not in_view: continue
        pts=[]
        for i in range(9):
            tf=i/8.0
            px,py=_ll2px(rlon0+tf*(rlon1-rlon0), rlat0+tf*(rlat1-rlat0), cx_lon,cy_lat,span_deg,W,H)
            pts.append((px,py))
        lw=max(2,int(rw*W/(span_deg*8)))
        draw.line(pts, fill=(60,140,210,55),  width=lw+8)
        draw.line(pts, fill=(100,185,240,110), width=lw+3)
        draw.line(pts, fill=(185,235,255,230), width=max(1,lw))

def _draw_labels(draw, cx_lon, cy_lat, span_deg, W, H):
    aspect=W/H; half_lon=span_deg*aspect*0.5; half_lat=span_deg*0.5
    lon0,lon1=cx_lon-half_lon, cx_lon+half_lon
    lat0,lat1=cy_lat-half_lat, cy_lat+half_lat
    placed=[]
    def _place(text, px, py, font, col, shd):
        try:    bbox=draw.textbbox((px,py),text,font=font,anchor="mm")
        except Exception as _exc:
            logger.warning("[_draw_labels._place] gagal menjalankan textbbox(): %s", _exc)
            w=len(text)*6; bbox=(px-w//2,py-7,px+w//2,py+7)
        for ob in placed:
            if not(bbox[2]<ob[0] or bbox[0]>ob[2] or bbox[3]<ob[1] or bbox[1]>ob[3]): return
        placed.append(bbox)
        draw.text((px+1,py+1),text,font=font,fill=shd,anchor="mm")
        draw.text((px,py),   text,font=font,fill=col,anchor="mm")
    try:
        from render import get_font
        fs=get_font("sans",10); fm=get_font("sans",12); fl=get_font("sans",15)
    except Exception as _exc:
        logger.warning("[_draw_labels] gagal memuat modul opsional (render): %s", _exc)
        fs=fm=fl=None
    for (name,lon,lat,size) in COUNTRY_LABELS:
        if lon<lon0-2 or lon>lon1+2 or lat<lat0-2 or lat>lat1+2: continue
        px,py=_ll2px(lon,lat,cx_lon,cy_lat,span_deg,W,H)
        f=fl if size>=14 else (fm if size>=11 else fs)
        _place(name,px,py,f,(240,235,220,225),(20,15,10,160))
    for (name,lon,lat,size) in OCEAN_LABELS:
        if lon<lon0-5 or lon>lon1+5 or lat<lat0-5 or lat>lat1+5: continue
        px,py=_ll2px(lon,lat,cx_lon,cy_lat,span_deg,W,H)
        f=fl if size>=14 else fm
        _place(name,px,py,f,(160,205,245,185),(20,40,80,125))


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  PERSPECTIVE TILT
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _find_perspective_coeffs(source_coords, target_coords):
    matrix=[]
    for s,t in zip(source_coords,target_coords):
        matrix.append([t[0],t[1],1,0,0,0,-s[0]*t[0],-s[0]*t[1]])
        matrix.append([0,0,0,t[0],t[1],1,-s[1]*t[0],-s[1]*t[1]])
    A=np.matrix(matrix,dtype=np.float64)
    B=np.array(source_coords).reshape(8)
    res=np.dot(np.linalg.pinv(A),B)
    return np.array(res).flatten().tolist()

def _apply_perspective_tilt(img, tilt_deg, W, H):
    if tilt_deg<1.0: return img
    tilt_rad=math.radians(min(tilt_deg,62.0))
    compression=1.0-math.sin(tilt_rad)*0.52
    top_w=int(W*compression); top_x0=(W-top_w)//2
    coeffs=_find_perspective_coeffs(
        [(top_x0,int(H*0.03)),(top_x0+top_w,int(H*0.03)),(W,H),(0,H)],
        [(0,0),(W,0),(W,H),(0,H)]
    )
    warped=img.transform((W,H),Image.PERSPECTIVE,coeffs,Image.BICUBIC)
    sky=Image.new("RGBA",(W,H),(0,0,0,0)); sd=ImageDraw.Draw(sky)
    sky_h=int(H*0.09*math.sin(tilt_rad))
    for y in range(sky_h):
        alpha=int(230*(1.0-y/max(1,sky_h)))
        # Warm sky gradient: upper blue, lower orange-haze
        r=int(135+y/max(1,sky_h)*80); g=int(165+y/max(1,sky_h)*40); b=int(215-y/max(1,sky_h)*60)
        sd.line([(0,y),(W,y)],fill=(r,g,b,alpha))
    result=Image.alpha_composite(warped.convert("RGBA"),sky)
    return result.convert("RGBA")

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  VIGNETTE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _apply_vignette(canvas, W, H, strength=0.72):
    yy=np.linspace(-1,1,H,dtype=np.float32); xx=np.linspace(-1,1,W,dtype=np.float32)
    gx,gy=np.meshgrid(xx,yy)
    d=np.sqrt(gx**2+gy**2).clip(0,1)
    vig=(np.cos(d.clip(0,1)*math.pi/2)**2.5).clip(0,1)
    vig_min=1.0-strength
    vig_factor=(vig_min+(1.0-vig_min)*vig)
    arr=np.array(canvas,dtype=np.float32)
    for ch in range(3): arr[:,:,ch]*=vig_factor
    return Image.fromarray(np.clip(arr,0,255).astype(np.uint8),"RGBA")

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  MAIN RENDER
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _render_cinema_map_9d(W, H, cx_lon, cy_lat, span_deg, tilt_deg=0.0,
                           style="johnny_harris_cinema", sun_az=315.0,
                           params=None, t=0.0):
    params = params or {}
    zoom   = 6 if span_deg>25 else (7 if span_deg>12 else 8)
    rW     = min(W*2, 2560); rH = min(H*2, 1440)
    dem, _ = _build_dem_patch(cx_lon, cy_lat, span_deg, rW, rH, zoom=zoom)

    terrain_rgb = _render_terrain_9d(dem, rW, rH, cx_lon, cy_lat,
                                      sun_az=sun_az, sun_alt=20.0, tilt=tilt_deg)
    canvas = Image.fromarray(terrain_rgb.astype(np.uint8),"RGB").resize((W,H),Image.LANCZOS).convert("RGBA")

    # Rivers
    rl=Image.new("RGBA",(W,H),(0,0,0,0)); rd=ImageDraw.Draw(rl)
    _draw_rivers(rd,cx_lon,cy_lat,span_deg,W,H)
    canvas=Image.alpha_composite(canvas,rl)

    # Labels
    ll=Image.new("RGBA",(W,H),(0,0,0,0)); ld=ImageDraw.Draw(ll)
    _draw_labels(ld,cx_lon,cy_lat,span_deg,W,H)
    canvas=Image.alpha_composite(canvas,ll)

    # Perspective
    if tilt_deg>2:
        canvas=_apply_perspective_tilt(canvas,tilt_deg,W,H)

    # Vignette (stronger for drama)
    canvas=_apply_vignette(canvas,W,H,strength=0.78)

    # Clouds
    if params.get("clouds",True):
        canvas=_composite_clouds_v9(canvas,W,H,t,params)

    return canvas


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  ELEMENT HANDLER
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@register_element("cinemaMap", z_index=10)
def _handle_cinema_map(R, ctx, it):
    try:
        from render import get_t, get_until, env, make_easing, clamp01
    except Exception as _exc:
        logger.warning("[_handle_cinema_map] gagal memuat modul opsional (render): %s", _exc)
        get_t=lambda i,d: i.get("t",d); get_until=lambda i,d: i.get("until",d)
        env=lambda t,t0,u,fi,fo: min(1.0,(t-t0)/max(0.001,fi)) if t<t0+fi else (1.0 if t<u-fo else max(0.0,1.0-(t-(u-fo))/max(0.001,fo)))
        def make_easing(n):
            def _e(p): return 1.0-2**(-10*p) if p<1 else 1.0
            return _e
        clamp01=lambda x: max(0.0,min(1.0,x))

    t0=get_t(it,0.0); until=get_until(it,t0+8.0)
    alpha=env(ctx.t,t0,until,fin=it.get("fade_in",0.5),fout=it.get("fade_out",0.4))
    if alpha<=0.0: return

    cf=it.get("cam_from") or it.get("cam")
    ct=it.get("cam_to")   or cf
    if cf is None:
        try:
            cx_lon=ctx.cam.cx
            cy_lat=math.degrees(2*math.atan(math.exp(ctx.cam.cy))-math.pi/2)
            span_deg=ctx.cam.span
        except Exception as _exc:
            logger.warning("[_handle_cinema_map] gagal menjalankan degrees(): %s", _exc)
            cx_lon,cy_lat,span_deg=0.0,20.0,60.0
        tilt_deg=0.0
    else:
        ep=make_easing(it.get("easing","easeOutExpo"))
        p=ep(clamp01((ctx.t-t0)/max(0.001,until-t0)))
        cx_lon=cf[0]+p*(ct[0]-cf[0]); cy_lat=cf[1]+p*(ct[1]-cf[1])
        span_deg=cf[2]+p*(ct[2]-cf[2])
        tilt_f=cf[3] if len(cf)>3 else 0.0; tilt_t=ct[3] if len(ct)>3 else 0.0
        tilt_deg=tilt_f+p*(tilt_t-tilt_f)

    W,H=R.W,R.H
    params={
        "clouds":        it.get("clouds",True),
        "cloud_count":   it.get("cloud_count",7),
        "cloud_scale":   it.get("cloud_scale",0.38),
        "cloud_opacity": it.get("cloud_opacity",0.90),
        "cloud_drift":   it.get("cloud_drift",0.012),
    }
    map_img=_render_cinema_map_9d(W,H,cx_lon,cy_lat,span_deg,
                                   tilt_deg=tilt_deg,
                                   style=it.get("style","johnny_harris_cinema"),
                                   sun_az=it.get("sun_az",315.0),
                                   params=params, t=ctx.t)
    if alpha<1.0:
        arr=np.array(map_img,dtype=np.float32); arr[:,:,3]*=alpha
        map_img=Image.fromarray(arr.astype(np.uint8),"RGBA")
    ctx.canvas.paste(map_img,(0,0),map_img)

# print("✅ cinema_map_v2.py V9D written — 9D terrain with specular highlights!")
