import io, json
from django.http import HttpResponse, JsonResponse
from PIL import Image, ImageDraw, ImageFont

def pwa_manifest(request):
    data = {
        "name": "BIOAS - Barangay Integrated Operations & Assistance System",
        "short_name": "BIOAS Portal",
        "description": "Official Citizen Self-Service, Digital 201 QR ID, e-Summons & Barangay Command Portal",
        "start_url": "/login/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait-primary",
        "background_color": "#0f172a",
        "theme_color": "#1e3a8a",
        "icons": [
            {"src": "/pwa-icon/192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
            {"src": "/pwa-icon/512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}
        ]
    }
    return HttpResponse(json.dumps(data), content_type="application/manifest+json")

def pwa_service_worker(request):
    js = "self.addEventListener('install', e => self.skipWaiting());self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));self.addEventListener('fetch', e => { if (e.request.method !== 'GET') return; e.respondWith(fetch(e.request).catch(() => caches.match(e.request))); });"
    resp = HttpResponse(js, content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    return resp

def pwa_icon(request, size):
    sz = 512 if size >= 384 else 192
    im = Image.new("RGB", (sz, sz), "#1e3a8a"); d = ImageDraw.Draw(im)
    pad = int(sz * 0.08); d.rounded_rectangle([pad, pad, sz-pad, sz-pad], radius=int(sz*0.18), fill="#0f172a", outline="#f59e0b", width=max(4, sz//32))
    d.rectangle([int(sz*0.22), int(sz*0.18), int(sz*0.78), int(sz*0.24)], fill="#f59e0b")
    try: f1 = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", int(sz*0.21)); f2 = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", int(sz*0.08))
    except Exception:
        try: f1 = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", int(sz*0.21)); f2 = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", int(sz*0.08))
        except Exception: f1 = f2 = ImageFont.load_default()
    d.text((sz//2, int(sz*0.48)), "BIOAS", fill="#ffffff", font=f1, anchor="mm")
    d.text((sz//2, int(sz*0.70)), "OFFICIAL LGU APP", fill="#fbbf24", font=f2, anchor="mm")
    buf = io.BytesIO(); im.save(buf, format="PNG"); return HttpResponse(buf.getvalue(), content_type="image/png")

def pwa_install_qr(request):
    url = request.build_absolute_uri("/login/?install_app=1")
    try:
        import qrcode
        qr = qrcode.QRCode(box_size=8, border=2); qr.add_data(url); qr.make(fit=True)
        im = qr.make_image(fill_color="#0f172a", back_color="#ffffff").convert("RGB")
    except Exception:
        im = Image.new("RGB", (260, 260), "#ffffff"); ImageDraw.Draw(im).text((130,130), url, fill="#0f172a", anchor="mm")
    buf = io.BytesIO(); im.save(buf, format="PNG"); return HttpResponse(buf.getvalue(), content_type="image/png")
