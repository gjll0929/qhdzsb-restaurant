(function () {
  var form = document.getElementById('loginForm');
  var errEl = document.getElementById('err');
  var btn = document.getElementById('loginBtn');

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    errEl.textContent = '';
    btn.disabled = true;
    btn.textContent = '登录中…';

    fetch('/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        username: document.getElementById('username').value,
        password: document.getElementById('password').value
      })
    })
      .then(function (r) { return r.json().then(function (d) { return { status: r.status, data: d }; }); })
      .then(function (res) {
        if (res.data.ok) {
          location.href = '/';
        } else {
          errEl.textContent = res.data.error || '登录失败';
          btn.disabled = false;
          btn.textContent = '登 录';
        }
      })
      .catch(function () {
        errEl.textContent = '连接失败，请检查网络';
        btn.disabled = false;
        btn.textContent = '登 录';
      });
  });
})();
