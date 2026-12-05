from django.http import JsonResponse

IDLE_MODAL_JS = """
<div id="bioasIdleModal" style="display:none;position:fixed;inset:0;background:rgba(15,23,42,.78);z-index:99999;align-items:center;justify-content:center;font-family:system-ui,sans-serif;">
  <div style="background:#fff;border-radius:14px;max-width:410px;width:92%;padding:24px;box-shadow:0 20px 50px rgba(0,0,0,.35);text-align:center;">
    <div style="font-size:13px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#b91c1c;">Security Inactivity Warning</div>
    <h3 style="margin:8px 0 6px;font-size:19px;color:#0f172a;">Session Expiring Soon</h3>
    <p style="margin:0 0 16px;font-size:14px;color:#475569;line-height:1.45;">For data privacy protection, your session will automatically lock in <strong id="bioasIdleSecs" style="color:#b91c1c;">60</strong> seconds.</p>
    <div style="display:flex;gap:10px;justify-content:center;">
      <button type="button" id="bioasStayBtn" style="background:#1d4ed8;color:#fff;border:none;border-radius:8px;padding:10px 18px;font-weight:600;cursor:pointer;">Stay Signed In</button>
      <a href="/logout/" style="background:#f1f5f9;color:#334155;text-decoration:none;border-radius:8px;padding:10px 16px;font-weight:600;">Sign Out Now</a>
    </div>
  </div>
</div>
<script>
(function(){
  var maxSec = __MAX_SEC__, warnSec = __WARN_SEC__, idle = 0;
  var modal = document.getElementById('bioasIdleModal');
  var secEl = document.getElementById('bioasIdleSecs');
  function resetIdle(){ idle = 0; if(modal && modal.style.display === 'flex'){ modal.style.display = 'none'; } }
  ['mousemove','keydown','click','scroll','touchstart'].forEach(function(ev){ document.addEventListener(ev, resetIdle, {passive:true}); });
  var stayBtn = document.getElementById('bioasStayBtn');
  if(stayBtn){ stayBtn.addEventListener('click', function(){ resetIdle(); fetch(window.location.pathname, {headers:{'X-BIOAS-Ping':'1'}}).catch(function(){}); }); }
  setInterval(function(){
    idle++;
    var rem = maxSec - idle;
    if(rem <= 0){ window.location.href = '/logout/'; return; }
    if(rem <= warnSec && modal){ modal.style.display = 'flex'; if(secEl) secEl.textContent = rem; }
  }, 1000);
})();
</script>
"""

class TieredInactivityTimeoutMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
    def __call__(self, request):
        is_auth = bool(getattr(request, 'user', None) and request.user.is_authenticated)
        prof = getattr(request.user, 'staff_profile', None) if is_auth else None
        is_vaw = bool(prof and getattr(prof, 'role', '') == 'VAW_OFFICER')
        timeout_sec = 900 if is_vaw else 3600
        if is_auth:
            request.session.set_expiry(timeout_sec)
            if request.headers.get('X-BIOAS-Ping') == '1':
                return JsonResponse({'ok': True, 'timeout_sec': timeout_sec})
        response = self.get_response(request)
        ctype = response.get('Content-Type', '')
        if is_auth and 'text/html' in ctype and not getattr(response, 'streaming', False):
            warn_sec = 60 if is_vaw else 120
            snippet = IDLE_MODAL_JS.replace('__MAX_SEC__', str(timeout_sec)).replace('__WARN_SEC__', str(warn_sec)).encode('utf-8')
            if b'</body>' in response.content:
                response.content = response.content.replace(b'</body>', snippet + b'</body>', 1)
                if response.has_header('Content-Length'):
                    response['Content-Length'] = len(response.content)
        return response
