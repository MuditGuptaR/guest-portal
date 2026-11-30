(function () {
  var loginView = document.getElementById('login-view');
  var dashView = document.getElementById('dash-view');
  var loginErr = document.getElementById('login-err');
  var toast = document.getElementById('toast');
  var allLogs = [];

  function showToast(msg, isErr) {
    toast.textContent = msg;
    toast.className = 'toast show ' + (isErr ? 'err' : 'ok');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { toast.className = 'toast'; }, 3500);
  }

  async function api(url, body) {
    var opts = body ? {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    } : { method: 'GET' };
    var res = await fetch(url, opts);
    var data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Request failed');
    return data;
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function renderLogs() {
    var q = document.getElementById('log-filter').value.trim().toLowerCase();
    var filtered = allLogs.filter(function (l) {
      return !q || (l.identifier + ' ' + l.email + ' ' + l.ip + ' ' + l.auth_type).toLowerCase().indexOf(q) !== -1;
    });
    document.getElementById('logs-body').innerHTML = filtered.length
      ? filtered.map(function (l) {
          return '<tr><td>' + esc(l.created_at) + '</td><td><span class="badge">' + esc(l.auth_type) + '</span></td><td>' + esc(l.identifier) + '</td><td>' + esc(l.email || '-') + '</td><td>' + esc(l.ip || '') + '</td></tr>';
        }).join('')
      : '<tr><td colspan="5" style="color:var(--muted)">No logins found.</td></tr>';
  }

  function renderState(data) {
    document.getElementById('pin-display').textContent = data.pin;
    allLogs = data.logs || [];
    renderLogs();
    var tbody = document.getElementById('users-body');
    if (!data.users || !data.users.length) {
      tbody.innerHTML = '<tr><td colspan="4" style="color:var(--muted)">No member accounts yet.</td></tr>';
      return;
    }
    tbody.innerHTML = data.users.map(function (u) {
      return '<tr>' +
        '<td><strong>' + esc(u.username) + '</strong></td>' +
        '<td><span class="badge ' + (u.active ? 'ok' : '') + '">' + (u.active ? 'Active' : 'Disabled') + '</span></td>' +
        '<td>' + esc(u.created_at) + '</td>' +
        '<td class="row">' +
          '<button type="button" class="sec sm" data-act="toggle" data-id="' + u.id + '">' + (u.active ? 'Disable' : 'Enable') + '</button>' +
          '<button type="button" class="sec sm" data-act="reset" data-id="' + u.id + '" data-name="' + esc(u.username) + '">Reset PW</button>' +
          '<button type="button" class="del sm" data-act="delete" data-id="' + u.id + '" data-name="' + esc(u.username) + '">Delete</button>' +
        '</td></tr>';
    }).join('');
  }

  async function loadState() {
    try {
      var data = await api('/admin/api/state');
      loginView.classList.add('hidden');
      dashView.classList.remove('hidden');
      renderState(data);
    } catch (e) {
      dashView.classList.add('hidden');
      loginView.classList.remove('hidden');
    }
  }

  document.getElementById('login-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    loginErr.className = 'toast err';
    try {
      await api('/admin/api/login', { password: document.getElementById('admin-pw').value });
      document.getElementById('admin-pw').value = '';
      await loadState();
    } catch (err) {
      loginErr.textContent = err.message;
      loginErr.className = 'toast err show';
    }
  });

  document.getElementById('logout-btn').addEventListener('click', async function () {
    await api('/admin/api/logout', {});
    await loadState();
  });

  document.getElementById('pin-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    var np = document.getElementById('new-pin').value.trim();
    if (!np) return showToast('Enter a PIN first.', true);
    try {
      var d = await api('/admin/api/pin', { action: 'set', pin: np });
      document.getElementById('new-pin').value = '';
      document.getElementById('pin-display').textContent = d.pin;
      showToast('Guest PIN updated.');
    } catch (err) { showToast(err.message, true); }
  });

  document.getElementById('rand-pin-btn').addEventListener('click', async function () {
    try {
      var d = await api('/admin/api/pin', { action: 'random' });
      document.getElementById('pin-display').textContent = d.pin;
      showToast('Generated new PIN: ' + d.pin);
    } catch (err) { showToast(err.message, true); }
  });

  document.getElementById('add-user-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    var u = document.getElementById('new-user').value.trim();
    var p = document.getElementById('new-pass').value;
    try {
      await api('/admin/api/users', { action: 'create', username: u, password: p });
      document.getElementById('new-user').value = '';
      document.getElementById('new-pass').value = '';
      showToast('Created user "' + u + '".');
      await loadState();
    } catch (err) { showToast(err.message, true); }
  });

  document.getElementById('users-body').addEventListener('click', async function (e) {
    var btn = e.target.closest('button[data-act]');
    if (!btn) return;
    var act = btn.getAttribute('data-act');
    var id = Number(btn.getAttribute('data-id'));
    var name = btn.getAttribute('data-name');
    try {
      if (act === 'toggle') {
        await api('/admin/api/users', { action: 'toggle', id: id });
        showToast('User status updated.');
      } else if (act === 'reset') {
        var pw = prompt('New password for "' + name + '":');
        if (!pw) return;
        await api('/admin/api/users', { action: 'reset_password', id: id, password: pw });
        showToast('Password updated for "' + name + '".');
      } else if (act === 'delete') {
        if (!confirm('Delete user "' + name + '"?')) return;
        await api('/admin/api/users', { action: 'delete', id: id });
        showToast('Deleted user "' + name + '".');
      }
      await loadState();
    } catch (err) { showToast(err.message, true); }
  });

  document.getElementById('log-filter').addEventListener('input', renderLogs);
  document.getElementById('refresh-btn').addEventListener('click', loadState);
  loadState();
})();
