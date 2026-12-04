    let token = null, activeAlert = null;
    const el = id => document.getElementById(id);
    async function publicApi(path, body) {
      const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || `HTTP ${response.status}`);
      return response.json();
    }
    function setTab(name) {
      el('login-view').hidden = name !== 'login'; el('signup-view').hidden = name !== 'signup';
      el('tab-login').classList.toggle('active', name === 'login'); el('tab-signup').classList.toggle('active', name === 'signup');
    }
    el('tab-login').addEventListener('click', () => setTab('login'));
    el('tab-signup').addEventListener('click', () => setTab('signup'));
    async function enterSession(accessToken) {
      token = accessToken;
      const me = await api('/api/me');
      el('identity').textContent = `${me.tenant_id} · ${me.role}`;
      el('login-panel').hidden = true; el('dashboard').style.display = 'block'; el('logout').hidden = false;
      await refresh();
    }
    el('signup-form').addEventListener('submit', async event => {
      event.preventDefault(); el('signup-message').textContent = '';
      try {
        const result = await publicApi('/auth/signup', Object.fromEntries(new FormData(event.target)));
        el('signup-message').textContent = result.message;
        if (result.verification_url) { const link = document.createElement('a'); link.href = result.verification_url; link.textContent = ' Verify now (local development)'; el('signup-message').append(link); }
      } catch (error) { el('signup-message').textContent = error.message; }
    });
    async function initGoogle() {
      const config = await fetch('/auth/config').then(r => r.json());
      if (!config.google_client_id) { document.querySelectorAll('.google-slot').forEach(slot => { slot.textContent = 'Google sign-in is available when configured.'; slot.classList.add('auth-note'); }); return; }
      for (let i = 0; i < 40 && !window.google?.accounts?.id; i++) await new Promise(resolve => setTimeout(resolve, 100));
      if (!window.google?.accounts?.id) return;
      const google = window.google.accounts.id;
      google.initialize({ client_id: config.google_client_id, callback: async ({credential}) => {
        try {
          if (!el('dashboard').hidden && el('dashboard').style.display === 'block') {
            await api('/auth/google/link', { method: 'POST', body: JSON.stringify({ credential }) });
            el('link-message').textContent = 'Google account linked.';
          } else if (!el('signup-view').hidden) {
            const form = new FormData(el('signup-form'));
            const result = await publicApi('/auth/google/signup', { tenant_id: form.get('tenant_id'), name: form.get('name'), market: form.get('market'), credential });
            await enterSession(result.access_token);
          } else {
            const tenant_id = new FormData(el('login-form')).get('tenant_id');
            const result = await publicApi('/auth/google/login', { tenant_id, credential });
            await enterSession(result.access_token);
          }
        } catch (error) { el(!el('signup-view').hidden ? 'signup-message' : el('dashboard').style.display === 'block' ? 'link-message' : 'login-error').textContent = error.message; }
      }});
      for (const id of ['google-login', 'google-signup', 'google-link']) google.renderButton(el(id), { theme: 'outline', size: 'large', width: 280, text: 'continue_with' });
    }
    initGoogle().catch(() => { document.querySelectorAll('.google-slot').forEach(slot => slot.textContent = 'Google sign-in is temporarily unavailable.'); });
    const verification = new URLSearchParams(location.hash.slice(1)).get('verify');
    if (verification) publicApi('/auth/verify-email', {token: verification}).then(() => { el('login-error').textContent = 'Email verified. Sign in to continue.'; history.replaceState(null, '', '/'); }).catch(error => { el('login-error').textContent = error.message; history.replaceState(null, '', '/'); });
    async function api(path, options = {}) {
      const response = await fetch(path, { ...options, headers: { 'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json', ...(options.headers || {}) } });
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || `HTTP ${response.status}`);
      return response.json();
    }
    function cell(row, value) { const td = document.createElement('td'); td.textContent = value ?? '—'; row.append(td); }
    async function refresh() {
      try {
        const [alerts, orders, analytics] = await Promise.all([api('/api/alerts'), api('/api/orders'), api('/api/analytics')]);
        el('metric-alerts').textContent = alerts.length;
        el('metric-open').textContent = alerts.filter(alert => alert.status !== 'closed').length;
        el('metric-orders').textContent = orders.length;
        el('metric-markets').textContent = new Set(analytics.map(item => item.market)).size;
        el('summary').textContent = `${alerts.length} recent alerts · ${orders.length} recent orders · refreshed ${new Date().toLocaleTimeString()}`;
        el('alerts').replaceChildren();
        for (const alert of alerts) {
          const row = document.createElement('tr'); row.dataset.id = alert.alert_id;
          for (const value of [alert.rule, alert.order_id, alert.severity, alert.status, new Date(alert.created_at).toLocaleString()]) cell(row, value);
          row.addEventListener('click', () => inspect(alert.alert_id)); el('alerts').append(row);
        }
        el('orders').replaceChildren();
        for (const order of orders) { const row = document.createElement('tr'); for (const value of [order.order_id, order.market, `${order.amount ?? '—'} ${order.currency ?? ''}`, order.payment_status, order.shipment_status]) cell(row, value); el('orders').append(row); }
        el('analytics').replaceChildren();
        for (const item of analytics) { const p = document.createElement('p'); p.textContent = `${item.market}: ${item.orders} orders · ${item.gross} ${item.currency} gross`; el('analytics').append(p); }
        if (!analytics.length) el('analytics').textContent = 'Waiting for order facts.';
        if (!alerts.length) el('alerts').innerHTML = '<tr><td colspan="5" class="muted">No recent alerts.</td></tr>';
        if (!orders.length) el('orders').innerHTML = '<tr><td colspan="5" class="muted">No recent orders.</td></tr>';
      } catch (error) { el('summary').textContent = error.message; }
    }
    async function inspect(id) {
      try {
        const alert = await api('/api/alerts/' + encodeURIComponent(id)); activeAlert = id;
        el('investigation-empty').hidden = true; el('investigation').hidden = false;
        el('alert-title').textContent = `${alert.rule} · ${alert.order_id}`;
        el('evidence').textContent = JSON.stringify(alert.evidence, null, 2);
        el('alert-status').value = alert.status;
      } catch (error) { el('summary').textContent = error.message; }
    }
    el('login-form').addEventListener('submit', async event => {
      event.preventDefault(); el('login-error').textContent = '';
      const form = new FormData(event.target);
      try {
        const response = await fetch('/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.fromEntries(form)) });
        if (!response.ok) throw new Error('Invalid organization, email or password');
        await enterSession((await response.json()).access_token);
      } catch (error) { el('login-error').textContent = error.message; }
    });
    function clearSession(message = '') {
      token = null; activeAlert = null;
      el('login-panel').hidden = false; el('dashboard').style.display = 'none';
      el('logout').hidden = true; el('identity').textContent = '';
      el('login-error').textContent = message;
    }
    el('logout').addEventListener('click', async () => {
      let remoteError = null;
      try { await api('/auth/logout', { method: 'POST' }); }
      catch (error) { remoteError = error; }
      clearSession(remoteError ? 'Server sign-out could not be confirmed. Your local session was cleared.' : '');
    });
    el('password-form').addEventListener('submit', async event => {
      event.preventDefault(); el('password-message').textContent = '';
      const form = new FormData(event.target);
      try {
        await api('/auth/change-password', { method: 'POST', body: JSON.stringify(Object.fromEntries(form)) });
        event.target.reset();
        clearSession('Password changed. Sign in again with your new password.');
      } catch (error) { el('password-message').textContent = error.message; }
    });
    el('refresh').addEventListener('click', refresh);
    el('save-status').addEventListener('click', async () => { if (!activeAlert) return; try { await api('/api/alerts/' + encodeURIComponent(activeAlert) + '/status', { method: 'PATCH', body: JSON.stringify({ status: el('alert-status').value }) }); await refresh(); } catch (error) { el('summary').textContent = error.message; } });
    el('export').addEventListener('click', async event => { event.preventDefault(); try { const response = await fetch('/api/export/orders.csv', { headers: { Authorization: 'Bearer ' + token } }); if (!response.ok) throw new Error('Export failed'); const blob = await response.blob(); const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'orders.csv'; a.click(); URL.revokeObjectURL(url); } catch (error) { el('summary').textContent = error.message; } });
