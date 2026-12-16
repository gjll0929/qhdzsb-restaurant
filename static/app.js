(function () {
  'use strict';
  var IS_ADMIN = !!window.IS_ADMIN;
  var ROLE = (window.CURRENT_USER && window.CURRENT_USER.role) || 'viewer';
  var CAN_MANAGE = ROLE === 'admin' || ROLE === 'keeper';   // 可入库、管理出库单
  var ROLE_TEXT = { admin: '管理员', keeper: '库管员', viewer: '只读' };
  var CATEGORIES = window.CATEGORIES || [];
  var $ = function (id) { return document.getElementById(id); };

  var state = {
    items: [],
    keyword: '',
    category: '',
    currentTab: 'stock',
    stockType: 'in',
    stockItemId: null,
    stockPhotos: []
  };

  /* ---------- 工具 ---------- */
  function api(url, opts) {
    opts = opts || {};
    opts.headers = opts.headers || {};
    if (opts.body && typeof opts.body !== 'string') {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) throw new Error(d.error || ('请求失败 ' + r.status));
        return d;
      });
    });
  }
  function fmtNum(n) {
    n = Number(n || 0);
    return Number.isInteger(n) ? String(n) : n.toFixed(2);
  }
  var toastTimer;
  function toast(msg) {
    var el = $('toast');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('show'); }, 2000);
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  function icon(name, cls) {
    return '<svg class="ico' + (cls ? ' ' + cls : '') + '" aria-hidden="true"><use href="#i-' + name + '"></use></svg>';
  }
  function openModal(id) { $(id).classList.add('show'); document.body.classList.add('modal-open'); }
  function closeModal(id) {
    $(id).classList.remove('show');
    if (!document.querySelector('.modal.show')) document.body.classList.remove('modal-open');
  }

  /* ---------- 用户栏 ---------- */
  function renderUser() {
    $('userName').textContent = window.CURRENT_USER.username;
    $('userRole').textContent = ROLE_TEXT[ROLE] || ROLE;
    $('stockToolbar').style.display = IS_ADMIN ? 'flex' : 'none';
    $('newOrderBtn').style.display = CAN_MANAGE ? 'inline-flex' : 'none';
    $('clearRecordsBtn').style.display = IS_ADMIN ? 'inline-flex' : 'none';
  }

  /* ---------- 分类栏 ---------- */
  function renderCategoryBar() {
    var cats = ['全部'].concat(CATEGORIES);
    // 补充数据中出现的自定义分类
    state.items.forEach(function (it) {
      if (it.category && cats.indexOf(it.category) < 0) cats.push(it.category);
    });
    var unique = cats.filter(function (c, i) { return cats.indexOf(c) === i; });
    $('categoryBar').innerHTML = unique.map(function (c) {
      var val = (c === '全部') ? '' : c;
      var active = state.category === val ? ' active' : '';
      return '<button class="cat-chip' + active + '" data-cat="' + esc(val) + '">' + esc(c) + '</button>';
    }).join('');
  }

  /* ---------- 统计 ---------- */
  function applyStats(s) {
    if (!s) return;
    $('statSku').textContent = s.total_sku;
    $('statQty').textContent = fmtNum(s.total_qty);
    $('statValue').textContent = '¥' + fmtNum(s.stock_value);
    $('statLow').textContent = s.low_count;
    $('statLowCard').classList.toggle('alert', s.low_count > 0);
  }
  function loadStats() { /* 统计已随 /api/items 一并返回，无需单独请求 */ }

  /* ---------- 库存列表 ---------- */
  var itemsReq = null, itemsQueued = false;
  function loadItems() {
    if (itemsReq) { itemsQueued = true; return; }
    if (!state.items.length) $('loading').style.display = 'block';
    var req = api('/api/items').then(function (res) {
      state.items = res.items || [];
      applyStats(res.stats);
      $('loading').style.display = 'none';
      renderCategoryBar();
      renderList();
    }, function (e) {
      $('loading').style.display = 'none';
      toast(e.message);
    });
    itemsReq = req;
    req.then(function () {
      itemsReq = null;
      if (itemsQueued) { itemsQueued = false; loadItems(); }
    });
  }

  function renderList() {
    var list = $('itemList');
    var kw = (state.keyword || '').toLowerCase();
    var cat = state.category;
    // 搜索 + 分类全部在前端即时过滤，零请求、零等待
    var items = state.items.filter(function (it) {
      if (cat && it.category !== cat) return false;
      if (!kw) return true;
      var hay = ((it.name || '') + ' ' + (it.spec || '') + ' ' + (it.location || '') + ' ' + (it.category || '')).toLowerCase();
      return hay.indexOf(kw) >= 0;
    });
    var hasFilter = kw || cat;
    if (!items.length) {
      $('emptyState').style.display = 'block';
      $('emptySub').textContent = hasFilter ? '该条件下没有酒水，换个分类或关键词试试' : (IS_ADMIN ? '点上方“添加酒水”添加第一款酒水' : '请联系管理员添加');
      list.innerHTML = '';
      return;
    }
    $('emptyState').style.display = 'none';
    list.innerHTML = items.map(function (it) {
      var meta = [];
      meta.push('<span class="tag">' + esc(it.category || '未分类') + '</span>');
      if (it.spec) meta.push('<span>规格 ' + esc(it.spec) + '</span>');
      if (it.location) meta.push('<span>' + icon('pin') + esc(it.location) + '</span>');
      meta.push('<span>进 ¥' + fmtNum(it.purchase_price) + ' · 售 ¥' + fmtNum(it.sale_price) + '</span>');
      var lowTag = it.low ? '<span class="tag low-tag">低库存 ≤' + fmtNum(it.low_stock_threshold) + '</span>' : '';
      var actions = '';
      if (CAN_MANAGE) {
        // 出库一律走「出库单」，库存卡片只保留入库（管理员另有编辑）
        actions = '<div class="item-actions">' +
          '<button class="act-in" data-act="in" data-id="' + it.id + '">' + icon('up') + '入库</button>' +
          (IS_ADMIN ? '<button class="act-edit" data-act="edit" data-id="' + it.id + '">' + icon('edit') + '编辑</button>' : '') +
          '</div>';
      }
      return '<div class="item-card' + (it.low ? ' low' : '') + '">' +
        '<div class="item-top">' +
          '<div class="item-main">' +
            '<div class="item-name">' + esc(it.name) + '</div>' +
            '<div class="item-meta">' + meta.join('') + lowTag + '</div>' +
          '</div>' +
          '<div class="item-qty"><span class="qty-num">' + fmtNum(it.quantity) + '</span><span class="qty-unit">' + esc(it.unit) + '</span></div>' +
        '</div>' + actions +
      '</div>';
    }).join('');
  }

  /* ---------- 编辑弹窗 ---------- */
  function fillCategorySelect() {
    var sel = $('f_category');
    var cur = sel.value;
    var extra = state.items.map(function (i) { return i.category; });
    var cats = CATEGORIES.concat(extra).filter(function (c, i, a) { return c && a.indexOf(c) === i; });
    sel.innerHTML = cats.map(function (c) { return '<option value="' + esc(c) + '">' + esc(c) + '</option>'; }).join('');
    if (cur) sel.value = cur;
  }

  function openEdit(item) {
    $('editTitle').textContent = item ? '编辑酒水' : '新增酒水';
    $('deleteBtn').style.display = item ? 'block' : 'none';
    fillCategorySelect();
    if (item) {
      $('editId').value = item.id;
      $('f_name').value = item.name;
      $('f_category').value = item.category;
      $('f_unit').value = item.unit;
      $('f_spec').value = item.spec;
      $('f_quantity').value = item.quantity;
      $('f_threshold').value = item.low_stock_threshold;
      $('f_purchase').value = item.purchase_price;
      $('f_sale').value = item.sale_price;
      $('f_location').value = item.location;
    } else {
      $('editForm').reset();
      $('editId').value = '';
      $('f_unit').value = '瓶';
      $('f_threshold').value = '5';
    }
    openModal('editModal');
  }

  function saveEdit() {
    var payload = {
      name: $('f_name').value.trim(),
      category: $('f_category').value,
      unit: $('f_unit').value.trim() || '瓶',
      spec: $('f_spec').value.trim(),
      quantity: $('f_quantity').value,
      low_stock_threshold: $('f_threshold').value,
      purchase_price: $('f_purchase').value,
      sale_price: $('f_sale').value,
      location: $('f_location').value.trim()
    };
    if (!payload.name) { toast('请填写名称'); return; }
    if (!/^\d+$/.test(String(payload.quantity).trim()) || !/^\d+$/.test(String(payload.low_stock_threshold).trim())) {
      toast('当前数量、低库存阈值必须为整数'); return;
    }
    var id = $('editId').value;
    var req = id ? api('/api/items/' + id, { method: 'PUT', body: payload })
                 : api('/api/items', { method: 'POST', body: payload });
    req.then(function () {
      closeModal('editModal');
      toast(id ? '已保存' : '已添加');
      loadItems();
    }).catch(function (e) { toast(e.message); });
  }

  function deleteItem() {
    var id = $('editId').value;
    if (!id) return;
    if (!confirm('确定删除这款酒水？此操作不可恢复。')) return;
    api('/api/items/' + id, { method: 'DELETE' }).then(function () {
      closeModal('editModal');
      toast('已删除');
      loadItems();
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------- 入库弹窗（出库统一走临时出库单） ---------- */
  function openStock(item) {
    state.stockItemId = item.id;
    state.stockType = 'in';
    state.stockPhotos = [];
    $('stockTitle').textContent = '入库';
    $('stockTarget').innerHTML = '<div class="st-name">' + esc(item.name) + '</div>' +
      '<div class="st-cur">当前库存：' + fmtNum(item.quantity) + ' ' + esc(item.unit) + '　|　阈值：' + fmtNum(item.low_stock_threshold) + '</div>';
    $('s_quantity').value = '';
    $('s_note').value = '';
    $('stockConfirm').textContent = '确认入库';
    $('stockConfirm').className = 'btn btn-primary';
    renderPhotos('inPhotos', state.stockPhotos);
    openModal('stockModal');
  }

  function confirmStock() {
    var raw = ($('s_quantity').value || '').trim();
    var qty = Number(raw);
    if (!raw || !isFinite(qty) || Math.floor(qty) !== qty || qty <= 0) { toast('入库数量必须为正整数'); return; }
    var payload = { type: 'in', quantity: qty, note: $('s_note').value.trim(), photos: state.stockPhotos };
    api('/api/items/' + state.stockItemId + '/stock', { method: 'POST', body: payload })
      .then(function () {
        closeModal('stockModal');
        toast('入库成功');
        loadItems();
      }).catch(function (e) { toast(e.message); });
  }

  /* ---------- 记录页（带缓存，二次进入秒开） ---------- */
  var recordsCache = [];
  var pendingRequests = [];

  function txPhotosHtml(photos) {
    if (!photos || !photos.length) return '';
    return '<div class="photo-grid rec-photos">' + photos.map(function (u) {
      return '<a class="ph-item" href="' + esc(u) + '" target="_blank" rel="noopener"><img src="' + esc(u) + '" alt="入库照片"></a>';
    }).join('') + '</div>';
  }

  function renderRecords(list) {
    var box = $('recordList');
    if (!list.length) {
      box.innerHTML = '<div class="empty-state"><svg class="empty-icon"><use href="#i-records"></use></svg><p>暂无出入库记录</p></div>';
      return;
    }
    box.innerHTML = list.map(function (t) {
      var isIn = t.type === 'in';
      var action = '';
      if (IS_ADMIN) {
        action = '<button class="rec-action" data-del-tx="' + t.id + '">删除</button>';
      } else if (ROLE === 'keeper') {
        action = t.pending_delete
          ? '<span class="rec-pending-tag">审批中</span>'
          : '<button class="rec-action" data-req-tx="' + t.id + '">申请删除</button>';
      }
      return '<div class="record-card">' +
        '<div class="record-top">' +
          '<div class="rec-icon ' + t.type + '">' + icon(isIn ? 'up' : 'down') + '</div>' +
          '<div class="rec-main">' +
            '<div class="rec-title">' + esc(t.item_name) + ' <span class="' + (isIn ? 'in-txt' : 'out-txt') + '">' + (isIn ? '入库' : '出库') + '</span></div>' +
            (t.note ? '<div class="rec-note">' + esc(t.note) + '</div>' : '') +
            '<div class="rec-time">' + esc(t.created_at) + ' · ' + esc(t.operator) + '</div>' +
          '</div>' +
          '<div class="rec-qty" style="color:' + (isIn ? 'var(--primary)' : '#C25E00') + '">' + (isIn ? '+' : '-') + fmtNum(t.quantity) + '</div>' +
        '</div>' +
        txPhotosHtml(t.photos) +
        action +
      '</div>';
    }).join('');
    Array.prototype.forEach.call(box.querySelectorAll('[data-del-tx]'), function (b) {
      b.addEventListener('click', function () {
        var id = b.getAttribute('data-del-tx');
        if (!confirm('确定删除这条记录？删除后不可恢复（不会改变当前库存）。')) return;
        api('/api/transactions/' + id, { method: 'DELETE' }).then(function () {
          toast('记录已删除'); loadRecords(); loadPendingRequests();
        }).catch(function (e) { toast(e.message); });
      });
    });
    Array.prototype.forEach.call(box.querySelectorAll('[data-req-tx]'), function (b) {
      b.addEventListener('click', function () {
        var id = b.getAttribute('data-req-tx');
        if (!confirm('删除记录需管理员审批，确定提交申请？')) return;
        api('/api/transaction-delete-requests', { method: 'POST', body: { transaction_id: Number(id) } }).then(function () {
          toast('已提交管理员审批'); loadRecords();
        }).catch(function (e) { toast(e.message); });
      });
    });
  }

  function loadRecords() {
    var box = $('recordList');
    if (!recordsCache.length) box.innerHTML = '<div class="loading">加载中…</div>';
    api('/api/transactions').then(function (res) {
      recordsCache = res.transactions || [];
      renderRecords(recordsCache);
      if (IS_ADMIN) loadPendingRequests();
    }).catch(function (e) { box.innerHTML = '<div class="empty-state">' + esc(e.message) + '</div>'; });
  }

  function renderPendingRequests() {
    var box = $('pendingBox');
    if (!IS_ADMIN || !pendingRequests.length) {
      box.style.display = 'none';
      box.innerHTML = '';
      return;
    }
    box.style.display = 'block';
    box.innerHTML = '<div class="pending-title">待审批的删除申请（' + pendingRequests.length + '）</div>' +
      pendingRequests.map(function (r) {
        var typeTxt = r.tx_type === 'in' ? '入库' : '出库';
        var summary = r.item_name
          ? esc(r.item_name) + ' · ' + typeTxt + ' ' + fmtNum(r.tx_quantity) + ' · ' + esc(r.tx_operator || '') + ' · ' + esc(r.tx_created_at || '')
          : '（原记录已不存在）';
        return '<div class="pending-card">' +
          '<div class="pending-info"><div class="pending-sum">' + summary + '</div>' +
          '<div class="pending-sub">申请人：' + esc(r.requester) + ' · ' + esc(r.created_at) + '</div></div>' +
          '<div class="pending-actions">' +
            '<button class="btn btn-ghost btn-sm" data-reject-req="' + r.id + '">驳回</button>' +
            '<button class="btn btn-danger btn-sm" data-approve-req="' + r.id + '">同意删除</button>' +
          '</div></div>';
      }).join('');
    Array.prototype.forEach.call(box.querySelectorAll('[data-approve-req]'), function (b) {
      b.addEventListener('click', function () {
        var id = b.getAttribute('data-approve-req');
        if (!confirm('同意后将永久删除该条记录（不改变当前库存），确定？')) return;
        api('/api/transaction-delete-requests/' + id + '/approve', { method: 'POST' }).then(function () {
          toast('已同意并删除记录'); loadRecords();
        }).catch(function (e) { toast(e.message); });
      });
    });
    Array.prototype.forEach.call(box.querySelectorAll('[data-reject-req]'), function (b) {
      b.addEventListener('click', function () {
        var id = b.getAttribute('data-reject-req');
        api('/api/transaction-delete-requests/' + id + '/reject', { method: 'POST' }).then(function () {
          toast('已驳回'); loadRecords();
        }).catch(function (e) { toast(e.message); });
      });
    });
  }

  function loadPendingRequests() {
    if (!IS_ADMIN) { $('pendingBox').style.display = 'none'; return; }
    api('/api/transaction-delete-requests').then(function (res) {
      pendingRequests = res.requests || [];
      renderPendingRequests();
    }).catch(function () { /* 静默 */ });
  }

  function openClearRecords() {
    $('clearPwd').value = '';
    $('clearErr').textContent = '';
    openModal('clearRecordsModal');
    setTimeout(function () { $('clearPwd').focus(); }, 200);
  }

  function confirmClearRecords() {
    var pwd = $('clearPwd').value;
    if (!pwd) { $('clearErr').textContent = '请输入管理员密码'; return; }
    api('/api/transactions/clear', { method: 'POST', body: { password: pwd } }).then(function (res) {
      closeModal('clearRecordsModal');
      toast('已清空 ' + (res.deleted || 0) + ' 条记录');
      recordsCache = [];
      pendingRequests = [];
      loadRecords();
    }).catch(function (e) {
      $('clearErr').textContent = e.message;
    });
  }

  /* ---------- 设置页 ---------- */
  function loadUsers() {
    if (!IS_ADMIN) { $('userSection').style.display = 'none'; return; }
    $('userSection').style.display = 'block';
    api('/api/users').then(function (res) {
      $('userList').innerHTML = res.users.map(function (u) {
        var isSelf = u.id === window.CURRENT_USER.id;
        var rtxt = ROLE_TEXT[u.role] || '只读';
        return '<div class="user-row"><div class="user-info">' +
          '<span>' + esc(u.username) + '</span>' +
          '<span class="user-role ' + esc(u.role) + '">' + rtxt + '</span>' +
          '</div>' + (isSelf ? '<span style="font-size:12px;color:var(--text-3)">当前</span>' :
          '<button class="user-del" data-uid="' + u.id + '">删除</button>') + '</div>';
      }).join('');
      Array.prototype.forEach.call($('userList').querySelectorAll('.user-del'), function (b) {
        b.addEventListener('click', function () {
          var uid = b.getAttribute('data-uid');
          if (!confirm('确定删除该成员？')) return;
          api('/api/users/' + uid, { method: 'DELETE' }).then(function () {
            toast('已删除'); loadUsers();
          }).catch(function (e) { toast(e.message); });
        });
      });
    });
  }

  function switchTab(tab) {
    state.currentTab = tab;
    Array.prototype.forEach.call(document.querySelectorAll('.nav-item'), function (n) {
      n.classList.toggle('active', n.getAttribute('data-tab') === tab);
    });
    var showStock = tab === 'stock';
    $('statsGrid').parentNode.style.display = showStock ? 'block' : 'none';
    document.querySelector('.filter-wrap').style.display = showStock ? 'block' : 'none';
    $('listWrap').style.display = showStock ? 'block' : 'none';
    $('stockToolbar').style.display = (showStock && IS_ADMIN) ? 'flex' : 'none';
    $('ordersPanel').style.display = tab === 'orders' ? 'block' : 'none';
    $('recordsPanel').style.display = tab === 'records' ? 'block' : 'none';
    $('settingsPanel').style.display = tab === 'settings' ? 'block' : 'none';
    if (tab === 'orders') { if (orderState.orders.length) renderOrders(); loadOrders(); }
    if (tab === 'records') {
      if (recordsCache.length) renderRecords(recordsCache);
      loadRecords();
      if (IS_ADMIN) loadPendingRequests();
    }
    if (tab === 'settings') loadUsers();
    window.scrollTo(0, 0);
  }

  /* ================= 临时出库单 ================= */
  var ROOMS = ['北戴河', '山海关', '天马', '青龙', '夷齐', '15楼', '其他'];
  var MAX_PHOTOS = 4;

  var orderState = {
    status: 'open',
    orders: [],
    allItems: [],        // 库存全部条目（用于下拉）
    editRows: [],        // 编辑单据的明细行 [{item_id, category, out_qty}]
    room: '',            // 当前勾选的厅房
    signature: null,     // 已保存的签字图片地址（编辑时）
    signDrawn: false,    // 本次是否新签了字
    photos: [],          // 建单照片（已保存地址 或 新图 dataURL）
    settleOrder: null,   // 当前结算单据
    settleQty: {},       // 明细id -> 退回数量
    settlePhotos: []     // 结算现场照片
  };

  var sign = { ctx: null, drawing: false, hasInk: false, bound: false };

  function todayStr() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }

  function loadOrders() {
    var box = $('orderList');
    if (!orderState.orders.length) box.innerHTML = '<div class="loading">加载中…</div>';
    return api('/api/temp-orders?status=' + encodeURIComponent(orderState.status)).then(function (res) {
      orderState.orders = res.orders || [];
      renderOrders();
    }).catch(function (e) { box.innerHTML = '<div class="empty-state">' + esc(e.message) + '</div>'; });
  }

  function renderOrders() {
    var box = $('orderList');
    if (!orderState.orders.length) {
      var label = orderState.status === 'open' ? '暂无待结算单据' :
                  orderState.status === 'settled' ? '暂无已结算单据' : '暂无单据';
      box.innerHTML = '<div class="empty-state"><svg class="empty-icon"><use href="#i-orders"></use></svg><p>' + label + '</p>' +
        '<p class="empty-sub">' + (CAN_MANAGE ? '点上方“新建单据”开始' : '') + '</p></div>';
      return;
    }
    box.innerHTML = orderState.orders.map(function (o) {
      var isOpen = o.status === 'open';
      var preview = (o.items || []).slice(0, 4).map(function (i) {
        return esc(i.item_name) + ' ×' + fmtNum(i.out_qty);
      }).join('、');
      if ((o.items || []).length > 4) preview += ' 等';
      var subParts = [esc(o.bill_date)];
      subParts.push(o.signature ? '使用人已签' : ('使用人 ' + esc(o.user_name || '—')));
      if ((o.photos || []).length) subParts.push('酒水照片 ' + o.photos.length);
      if (!isOpen && (o.settle_photos || []).length) subParts.push('结算照片 ' + o.settle_photos.length);
      return '<div class="order-card ' + (isOpen ? '' : 'settled') + '" data-oid="' + o.id + '">' +
        '<div class="order-top">' +
          '<div><div class="order-room">' + esc(o.room_name) + '</div>' +
          '<div class="order-date">' + subParts.join(' · ') + '</div></div>' +
          '<span class="order-status ' + o.status + '">' + (isOpen ? '待结算' : '已结算') + '</span>' +
        '</div>' +
        '<div class="order-meta"><span>品种 <b>' + o.item_count + '</b></span>' +
          '<span>出库合计 <b>' + fmtNum(o.total_out) + '</b></span>' +
          (isOpen ? '' : '<span>实用 <b>' + fmtNum(o.total_used) + '</b></span>') +
          (o.note ? '<span>备注 ' + esc(o.note) + '</span>' : '') + '</div>' +
        '<div class="order-preview">' + (preview || '（无明细）') + '</div>' +
        (isOpen ? '<div class="order-hint">用餐结束后点击结算清点 →</div>' : '') +
      '</div>';
    }).join('');
    Array.prototype.forEach.call(box.querySelectorAll('.order-card'), function (card) {
      card.addEventListener('click', function () {
        openOrderDetail(parseInt(card.getAttribute('data-oid'), 10));
      });
    });
  }

  function photoGridHtml(list) {
    if (!list || !list.length) return '';
    return '<div class="photo-grid detail-photos">' + list.map(function (u) {
      return '<a class="ph-item" href="' + esc(u) + '" target="_blank" rel="noopener"><img src="' + esc(u) + '" alt="照片"></a>';
    }).join('') + '</div>';
  }

  function signHtml(o) {
    if (o.signature) {
      return '<img class="sign-img detail-sign" src="' + esc(o.signature) + '" alt="使用人签字">';
    }
    return esc(o.user_name || '—');
  }

  function openOrderDetail(oid) {
    api('/api/temp-orders/' + oid).then(function (res) {
      var o = res.order;
      var isOpen = o.status === 'open';
      $('orderDetailTitle').textContent = o.room_name + ' · 出库单';
      var rows = o.items.map(function (i) {
        return '<tr>' +
          '<td class="name">' + esc(i.item_name) + '</td>' +
          '<td>' + fmtNum(i.out_qty) + '</td>' +
          (isOpen ? '' : '<td>' + fmtNum(i.return_qty) + '</td><td class="used">' + fmtNum(i.used_qty) + '</td>') +
          '</tr>';
      }).join('');
      var thead = isOpen
        ? '<tr><th style="text-align:left">品名</th><th>出库</th></tr>'
        : '<tr><th style="text-align:left">品名</th><th>出库</th><th>退回</th><th>实用</th></tr>';
      var html = '<div class="detail-head">' +
        '<div class="dh-room">' + esc(o.room_name) + '</div>' +
        '<div class="dh-grid">' +
          '<div>日期：' + esc(o.bill_date) + '</div>' +
          '<div>状态：' + (isOpen ? '待结算' : '已结算') + '</div>' +
          '<div>开单人：' + esc(o.operator) + '</div>' +
          (o.settled_at ? '<div>结算时间：' + esc(o.settled_at) + '</div>' : '') +
          (o.note ? '<div style="grid-column:1/-1">备注：' + esc(o.note) + '</div>' : '') +
        '</div>' +
        '<div class="dh-sign"><span>使用人签字：</span>' + signHtml(o) + '</div>' +
        '</div>' +
        '<table class="detail-table"><thead>' + thead + '</thead><tbody>' + rows + '</tbody></table>';
      if (!isOpen) {
        html += '<div class="detail-foot">本餐实际使用量合计 <b>' + fmtNum(o.total_used) + '</b></div>';
      }
      if ((o.photos || []).length) {
        html += '<div class="detail-photos-title">酒水照片</div>' + photoGridHtml(o.photos);
      }
      if (!isOpen && (o.settle_photos || []).length) {
        html += '<div class="detail-photos-title">结算现场照片</div>' + photoGridHtml(o.settle_photos);
      }
      $('orderDetailBody').innerHTML = html;

      var foot = '';
      if (CAN_MANAGE && isOpen) {
        foot = (IS_ADMIN ? '<button class="btn btn-ghost" id="odDelete">删除</button>' : '') +
               '<button class="btn btn-ghost" id="odEdit">编辑</button>' +
               '<button class="btn btn-primary" id="odSettle">结算清点</button>';
      } else {
        foot = '<button class="btn btn-ghost" data-close="orderDetailModal">关闭</button>';
      }
      $('orderDetailFoot').innerHTML = foot;
      if (CAN_MANAGE && isOpen) {
        $('odSettle').addEventListener('click', function () { closeModal('orderDetailModal'); openSettle(o); });
        $('odEdit').addEventListener('click', function () { closeModal('orderDetailModal'); openOrderEdit(o); });
        if (IS_ADMIN) {
          $('odDelete').addEventListener('click', function () {
            if (!confirm('确定删除这张待结算单据？')) return;
            api('/api/temp-orders/' + o.id, { method: 'DELETE' }).then(function () {
              closeModal('orderDetailModal'); toast('已删除'); loadOrders();
            }).catch(function (e) { toast(e.message); });
          });
        }
      }
      openModal('orderDetailModal');
    }).catch(function (e) { toast(e.message); });
  }

  // ---------- 照片处理（压缩后以 dataURL 提交） ----------
  function compressImage(file) {
    return new Promise(function (resolve) {
      var reader = new FileReader();
      reader.onload = function () {
        var img = new Image();
        img.onload = function () {
          var maxSide = 1280;
          var w = img.width, h = img.height;
          var scale = Math.min(1, maxSide / Math.max(w, h));
          var cw = Math.max(1, Math.round(w * scale)), ch = Math.max(1, Math.round(h * scale));
          var cv = document.createElement('canvas');
          cv.width = cw; cv.height = ch;
          var ctx = cv.getContext('2d');
          ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, cw, ch);
          ctx.drawImage(img, 0, 0, cw, ch);
          resolve(cv.toDataURL('image/jpeg', 0.72));
        };
        img.onerror = function () { resolve(null); };
        img.src = reader.result;
      };
      reader.onerror = function () { resolve(null); };
      reader.readAsDataURL(file);
    });
  }

  function renderPhotos(boxId, list) {
    var box = $(boxId);
    var html = list.map(function (src, i) {
      return '<div class="ph-item"><img src="' + esc(src) + '" alt="照片">' +
        '<button type="button" class="ph-del" data-idx="' + i + '">✕</button></div>';
    }).join('');
    if (list.length < MAX_PHOTOS) {
      html += '<label class="ph-add">' + icon('camera') + '<span>添加照片</span><input type="file" accept="image/*" multiple></label>';
    }
    box.innerHTML = html;
    Array.prototype.forEach.call(box.querySelectorAll('.ph-del'), function (b) {
      b.addEventListener('click', function () {
        list.splice(parseInt(b.getAttribute('data-idx'), 10), 1);
        renderPhotos(boxId, list);
      });
    });
    var fileInput = box.querySelector('.ph-add input');
    if (fileInput) {
      fileInput.addEventListener('change', function () {
        var files = Array.prototype.slice.call(fileInput.files || []);
        if (!files.length) return;
        var remain = MAX_PHOTOS - list.length;
        if (files.length > remain) {
          toast('最多 ' + MAX_PHOTOS + ' 张，已保留前 ' + remain + ' 张');
          files = files.slice(0, remain);
        }
        Promise.all(files.map(compressImage)).then(function (urls) {
          var okCount = 0;
          urls.forEach(function (u) { if (u) { list.push(u); okCount += 1; } });
          if (!okCount) toast('照片读取失败，请重新选择');
          renderPhotos(boxId, list);
        });
      });
    }
  }

  // ---------- 厅房勾选 ----------
  function renderRoomChips() {
    $('oe_roomChips').innerHTML = ROOMS.map(function (r) {
      var active = orderState.room === r ? ' active' : '';
      return '<button type="button" class="sel-chip' + active + '" data-room="' + esc(r) + '">' + esc(r) + '</button>';
    }).join('');
    Array.prototype.forEach.call($('oe_roomChips').querySelectorAll('.sel-chip'), function (b) {
      b.addEventListener('click', function () {
        orderState.room = b.getAttribute('data-room');
        renderRoomChips();
        if (orderState.room === '其他') $('oe_roomOther').focus();
      });
    });
    $('oe_roomOther').style.display = orderState.room === '其他' ? 'block' : 'none';
  }

  // ---------- 手写签字板 ----------
  function setupSignPad() {
    var cv = $('oe_signCanvas');
    var rect = cv.getBoundingClientRect();
    var width = rect.width || 300;
    var dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(width * dpr);
    cv.height = Math.round(130 * dpr);
    var ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.lineWidth = 2.4;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.strokeStyle = '#1f2937';
    sign.ctx = ctx;
    sign.drawing = false;
    sign.hasInk = false;
  }

  function bindSignPad() {
    if (sign.bound) return;
    sign.bound = true;
    var cv = $('oe_signCanvas');
    function start(clientX, clientY) {
      if (cv.style.display === 'none' || !sign.ctx) return;
      var r = cv.getBoundingClientRect();
      var x = clientX - r.left, y = clientY - r.top;
      sign.ctx.beginPath();
      sign.ctx.moveTo(x, y);
      sign.ctx.lineTo(x + 0.1, y + 0.1);
      sign.ctx.stroke();
      sign.drawing = true;
      orderState.signDrawn = true;
      if (!sign.hasInk) {
        sign.hasInk = true;
        $('oe_signHint').style.display = 'none';
      }
    }
    function move(clientX, clientY) {
      if (!sign.drawing || !sign.ctx) return;
      var r = cv.getBoundingClientRect();
      sign.ctx.lineTo(clientX - r.left, clientY - r.top);
      sign.ctx.stroke();
    }
    function stop() { sign.drawing = false; }

    if (window.PointerEvent) {
      cv.addEventListener('pointerdown', function (e) {
        e.preventDefault();
        try { cv.setPointerCapture(e.pointerId); } catch (err) { /* 忽略 */ }
        start(e.clientX, e.clientY);
      });
      cv.addEventListener('pointermove', function (e) {
        if (!sign.drawing) return;
        e.preventDefault();
        move(e.clientX, e.clientY);
      });
      cv.addEventListener('pointerup', stop);
      cv.addEventListener('pointercancel', stop);
    } else {
      // 老浏览器兜底：触摸事件
      cv.addEventListener('touchstart', function (e) {
        e.preventDefault();
        start(e.touches[0].clientX, e.touches[0].clientY);
      }, { passive: false });
      cv.addEventListener('touchmove', function (e) {
        e.preventDefault();
        move(e.touches[0].clientX, e.touches[0].clientY);
      }, { passive: false });
      cv.addEventListener('touchend', stop);
      cv.addEventListener('mousedown', function (e) { start(e.clientX, e.clientY); });
      cv.addEventListener('mousemove', function (e) { if (sign.drawing) move(e.clientX, e.clientY); });
      cv.addEventListener('mouseup', stop);
    }
  }

  function showSignMode() {
    var hasSaved = !!orderState.signature;
    $('oe_signImg').style.display = hasSaved ? 'block' : 'none';
    if (hasSaved) $('oe_signImg').src = orderState.signature;
    $('oe_signCanvas').style.display = hasSaved ? 'none' : 'block';
    $('oe_signHint').style.display = (hasSaved || sign.hasInk) ? 'none' : 'block';
  }

  function resetSign() {
    orderState.signature = null;
    orderState.signDrawn = false;
    $('oe_signImg').style.display = 'none';
    $('oe_signCanvas').style.display = 'block';
    $('oe_signHint').style.display = 'block';
    setupSignPad();
  }

  // ---------- 新建/编辑单据 ----------
  function openOrderEdit(order) {
    ensureAllItems().then(function () {
      if (order) {
        $('orderEditTitle').textContent = '编辑出库单';
        $('oe_id').value = order.id;
        $('oe_date').value = order.bill_date;
        $('oe_note').value = order.note || '';
        if (ROOMS.indexOf(order.room_name) >= 0 && order.room_name !== '其他') {
          orderState.room = order.room_name;
          $('oe_roomOther').value = '';
        } else {
          orderState.room = '其他';
          $('oe_roomOther').value = order.room_name || '';
        }
        orderState.signature = order.signature || null;
        orderState.signDrawn = false;
        orderState.photos = (order.photos || []).slice();
        orderState.editRows = order.items.map(function (i) {
          return { item_id: i.item_id, category: i.category, out_qty: i.out_qty, unit: i.unit };
        });
      } else {
        $('orderEditTitle').textContent = '新建出库单';
        $('oe_id').value = '';
        $('oe_date').value = todayStr();
        $('oe_note').value = '';
        $('oe_roomOther').value = '';
        orderState.room = '';
        orderState.signature = null;
        orderState.signDrawn = false;
        orderState.photos = [];
        orderState.editRows = [];
      }
      renderRoomChips();
      renderEditRows();
      renderPhotos('oePhotos', orderState.photos);
      openModal('orderEditModal');
      requestAnimationFrame(function () {
        if (orderState.signature) {
          showSignMode();
        } else {
          sign.hasInk = false;
          setupSignPad();
          showSignMode();
        }
      });
    }).catch(function (e) { toast(e.message); });
  }

  function saveOrderEdit() {
    var bill_date = $('oe_date').value;
    var note = $('oe_note').value.trim();
    var room_name = (orderState.room === '其他' ? $('oe_roomOther').value : (orderState.room || '')).trim();
    if (!bill_date) { toast('请选择用餐日期'); return; }
    if (!room_name) { toast(orderState.room === '其他' ? '请填写厅房名' : '请选择厅房名'); return; }
    var signature = '';
    if (orderState.signDrawn && sign.hasInk) {
      signature = $('oe_signCanvas').toDataURL('image/png');
    } else if (orderState.signature) {
      signature = orderState.signature;
    }
    if (!signature) { toast('请使用人在签字区手写签名'); return; }
    var items = [];
    for (var i = 0; i < orderState.editRows.length; i++) {
      var r = orderState.editRows[i];
      var qty = Number(r.out_qty);
      if (!r.item_id) { toast('第 ' + (i + 1) + ' 项未选择酒水'); return; }
      if (!isFinite(qty) || Math.floor(qty) !== qty || qty <= 0) { toast('第 ' + (i + 1) + ' 项出库数须为正整数'); return; }
      items.push({ item_id: r.item_id, out_qty: qty });
    }
    if (!items.length) { toast('请至少添加一项酒水'); return; }
    var payload = {
      bill_date: bill_date,
      room_name: room_name,
      note: note,
      items: items,
      signature: signature,
      photos: orderState.photos
    };
    var id = $('oe_id').value;
    var req = id ? api('/api/temp-orders/' + id, { method: 'PUT', body: payload })
                 : api('/api/temp-orders', { method: 'POST', body: payload });
    req.then(function () {
      closeModal('orderEditModal');
      toast(id ? '已保存' : '单据已创建');
      loadOrders(); loadItems();
    }).catch(function (e) { toast(e.message); });
  }

  function ensureAllItems() {
    // 库存列表已是全量数据，直接用内存里的，免一次请求，弹窗秒开
    if (state.items.length) {
      orderState.allItems = state.items;
      return Promise.resolve();
    }
    return api('/api/items').then(function (res) { orderState.allItems = res.items || []; });
  }

  function categoryOptions(selected) {
    // 用库存中实际出现的分类 + 预设分类，去重
    var cats = CATEGORIES.slice();
    orderState.allItems.forEach(function (it) { if (it.category && cats.indexOf(it.category) < 0) cats.push(it.category); });
    cats = cats.filter(function (c, i) { return cats.indexOf(c) === i; });
    return cats.map(function (c) {
      return '<option value="' + esc(c) + '"' + (c === selected ? ' selected' : '') + '>' + esc(c) + '</option>';
    }).join('');
  }

  function itemOptions(category, selected) {
    return orderState.allItems.filter(function (it) { return it.category === category; }).map(function (it) {
      return '<option value="' + it.id + '"' + (it.id === selected ? ' selected' : '') + '>' +
        esc(it.name) + (it.spec ? ' (' + esc(it.spec) + ')' : '') + ' · 存' + fmtNum(it.quantity) + esc(it.unit) + '</option>';
    }).join('') || '<option value="">该分类暂无库存</option>';
  }

  function renderEditRows() {
    var box = $('oeItems');
    if (!orderState.editRows.length) {
      box.innerHTML = '<div class="oe-empty">还没有明细，点"添加一项"选择酒水</div>';
    } else {
      box.innerHTML = orderState.editRows.map(function (r, idx) {
        return '<div class="oe-row" data-idx="' + idx + '">' +
          '<div><label>分类</label><select class="oe-cat">' + categoryOptions(r.category) + '</select></div>' +
          '<div><label>酒水</label><select class="oe-item">' + itemOptions(r.category, r.item_id) + '</select></div>' +
          '<div><label>出库数</label><input class="oe-qty" type="number" step="1" min="1" inputmode="numeric" value="' + r.out_qty + '"></div>' +
          '<button class="oe-del" title="移除">✕</button>' +
        '</div>';
      }).join('');
      Array.prototype.forEach.call(box.querySelectorAll('.oe-row'), function (row) {
        var idx = parseInt(row.getAttribute('data-idx'), 10);
        var catSel = row.querySelector('.oe-cat');
        var itemSel = row.querySelector('.oe-item');
        var qtyInput = row.querySelector('.oe-qty');
        catSel.addEventListener('change', function () {
          orderState.editRows[idx].category = catSel.value;
          orderState.editRows[idx].item_id = null;
          itemSel.innerHTML = itemOptions(catSel.value, null);
          orderState.editRows[idx].item_id = parseInt(itemSel.value, 10) || null;
          updateOeTotal();
        });
        itemSel.addEventListener('change', function () {
          orderState.editRows[idx].item_id = parseInt(itemSel.value, 10) || null;
          var it = orderState.allItems.find(function (x) { return x.id === orderState.editRows[idx].item_id; });
          if (it) orderState.editRows[idx].unit = it.unit;
        });
        qtyInput.addEventListener('input', function () {
          orderState.editRows[idx].out_qty = qtyInput.value;
          updateOeTotal();
        });
        row.querySelector('.oe-del').addEventListener('click', function () {
          orderState.editRows.splice(idx, 1);
          renderEditRows();
        });
      });
    }
    updateOeTotal();
  }

  function updateOeTotal() {
    var total = 0;
    orderState.editRows.forEach(function (r) { total += parseFloat(r.out_qty) || 0; });
    $('oeTotal').textContent = '共 ' + orderState.editRows.length + ' 项 · 出库合计 ' + fmtNum(total);
  }

  // ---------- 结算 ----------
  function openSettle(order) {
    orderState.settleOrder = order;
    orderState.settleQty = {};
    orderState.settlePhotos = [];
    $('settleInfo').innerHTML = '<div class="si-room">' + esc(order.room_name) + '</div>' +
      '<div style="color:var(--text-2);margin-top:4px">' + esc(order.bill_date) + (order.signature ? '' : ' · 使用人 ' + esc(order.user_name || '—')) + '</div>' +
      (order.signature ? '<div class="si-sign"><span>使用人签字：</span><img class="sign-img small" src="' + esc(order.signature) + '" alt="使用人签名"></div>' : '');
    $('settleRows').innerHTML = order.items.map(function (i) {
      orderState.settleQty[i.id] = 0;
      return '<div class="settle-row" data-id="' + i.id + '" data-out="' + i.out_qty + '">' +
        '<div><div class="sr-name">' + esc(i.item_name) + '</div>' +
        '<div class="sr-sub">出库 ' + fmtNum(i.out_qty) + ' ' + esc(i.unit) + '</div></div>' +
        '<div><label>退回数</label><input class="sr-return" type="number" step="1" min="0" inputmode="numeric" max="' + i.out_qty + '" value="0"></div>' +
        '<div class="sr-used"><label>实用</label><b class="sr-used-val">0</b></div>' +
      '</div>';
    }).join('');
    Array.prototype.forEach.call($('settleRows').querySelectorAll('.settle-row'), function (row) {
      var sid = parseInt(row.getAttribute('data-id'), 10);
      var outQty = parseFloat(row.getAttribute('data-out'));
      var input = row.querySelector('.sr-return');
      input.addEventListener('input', function () {
        var ret = Number(input.value);
        if (input.value === '' || !isFinite(ret) || ret < 0) ret = 0;
        ret = Math.floor(ret);
        if (ret > outQty) ret = outQty;
        if (String(ret) !== input.value) input.value = ret;
        orderState.settleQty[sid] = ret;
        row.querySelector('.sr-used-val').textContent = fmtNum(outQty - ret);
        updateSettleSummary();
      });
    });
    updateSettleSummary();
    renderPhotos('stPhotos', orderState.settlePhotos);
    openModal('settleModal');
  }

  function updateSettleSummary() {
    var o = orderState.settleOrder;
    var totalOut = 0, totalRet = 0;
    o.items.forEach(function (i) {
      totalOut += i.out_qty;
      totalRet += orderState.settleQty[i.id] || 0;
    });
    $('settleSummary').innerHTML = '出库合计 ' + fmtNum(totalOut) + ' · 退回合计 ' + fmtNum(totalRet) +
      ' · 本餐实用 <b>' + fmtNum(totalOut - totalRet) + '</b>';
  }

  function confirmSettle() {
    var o = orderState.settleOrder;
    var returns = o.items.map(function (i) {
      return { id: i.id, return_qty: orderState.settleQty[i.id] || 0 };
    });
    api('/api/temp-orders/' + o.id + '/settle', {
      method: 'POST',
      body: { returns: returns, photos: orderState.settlePhotos }
    }).then(function () {
        closeModal('settleModal');
        toast('结算完成，库存已按实用量扣减');
        loadOrders(); loadItems();
      }).catch(function (e) { toast(e.message); });
  }

  /* ---------- 事件绑定 ---------- */
  function bind() {
    $('addBtn').addEventListener('click', function () { openEdit(null); });
    $('saveBtn').addEventListener('click', saveEdit);
    $('deleteBtn').addEventListener('click', deleteItem);
    $('stockConfirm').addEventListener('click', confirmStock);

    // 弹窗关闭按钮统一委托处理（动态生成的按钮也能关闭）
    document.addEventListener('click', function (e) {
      var t = e.target && e.target.closest ? e.target.closest('[data-close]') : null;
      if (t) closeModal(t.getAttribute('data-close'));
    });

    Array.prototype.forEach.call(document.querySelectorAll('.quick-qty button'), function (b) {
      b.addEventListener('click', function () { $('s_quantity').value = b.getAttribute('data-qty'); });
    });

    $('clearRecordsBtn').addEventListener('click', openClearRecords);
    $('clearConfirmBtn').addEventListener('click', confirmClearRecords);
    $('clearPwd').addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); confirmClearRecords(); }
    });

    // 搜索：纯本地即时过滤，输入即出结果，不再请求服务器
    $('searchInput').addEventListener('input', function () {
      state.keyword = this.value.trim();
      renderList();
    });

    // 分类筛选：事件委托，点击即生效
    $('categoryBar').addEventListener('click', function (e) {
      var chip = e.target && e.target.closest ? e.target.closest('.cat-chip') : null;
      if (!chip) return;
      state.category = chip.getAttribute('data-cat') || '';
      renderCategoryBar();
      renderList();
    });

    // 库存卡片上的入库/出库/编辑：事件委托
    $('itemList').addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('[data-act]') : null;
      if (!btn) return;
      var id = parseInt(btn.getAttribute('data-id'), 10);
      var item = state.items.find(function (x) { return x.id === id; });
      if (!item) return;
      if (btn.getAttribute('data-act') === 'edit') openEdit(item);
      else openStock(item, btn.getAttribute('data-act'));
    });

    Array.prototype.forEach.call(document.querySelectorAll('.nav-item'), function (n) {
      n.addEventListener('click', function () { switchTab(n.getAttribute('data-tab')); });
    });

    // 临时出库单
    $('newOrderBtn').addEventListener('click', function () { openOrderEdit(null); });
    $('oe_addRow').addEventListener('click', function () {
      // 默认选第一个有库存的分类，减少一次手动选择
      var cat = CATEGORIES.find(function (c) {
        return orderState.allItems.some(function (it) { return it.category === c; });
      }) || CATEGORIES[0] || '白酒';
      var firstItem = orderState.allItems.find(function (it) { return it.category === cat; });
      orderState.editRows.push({
        item_id: firstItem ? firstItem.id : null,
        category: cat,
        out_qty: 1,
        unit: firstItem ? firstItem.unit : '瓶'
      });
      renderEditRows();
    });
    $('oe_saveBtn').addEventListener('click', saveOrderEdit);
    $('oe_signClear').addEventListener('click', resetSign);
    bindSignPad();
    $('settleConfirm').addEventListener('click', confirmSettle);

    Array.prototype.forEach.call(document.querySelectorAll('[data-ostatus]'), function (b) {
      b.addEventListener('click', function () {
        var st = b.getAttribute('data-ostatus');
        if (st === orderState.status) return;
        orderState.status = st;
        orderState.orders = [];   // 切换筛选时清空旧状态列表，避免串数据
        Array.prototype.forEach.call(document.querySelectorAll('[data-ostatus]'), function (x) {
          x.classList.toggle('active', x === b);
        });
        loadOrders();
      });
    });

    $('addUserBtn').addEventListener('click', function () {
      var payload = {
        username: $('newUsername').value.trim(),
        password: $('newPassword').value,
        role: $('newRole').value
      };
      if (!payload.username || payload.password.length < 6) { toast('用户名必填，密码至少6位'); return; }
      api('/api/users', { method: 'POST', body: payload }).then(function () {
        $('newUsername').value = ''; $('newPassword').value = '';
        toast('已添加成员'); loadUsers();
      }).catch(function (e) { toast(e.message); });
    });

    $('changePwdBtn').addEventListener('click', function () {
      var payload = { old_password: $('oldPwd').value, new_password: $('newPwd').value };
      if (payload.new_password.length < 6) { toast('新密码至少6位'); return; }
      api('/api/change-password', { method: 'POST', body: payload }).then(function () {
        $('oldPwd').value = ''; $('newPwd').value = '';
        toast('密码已修改');
      }).catch(function (e) { toast(e.message); });
    });

    $('logoutBtn').addEventListener('click', function () {
      api('/api/logout', { method: 'POST' }).then(function () { location.href = '/login'; });
    });

    $('menuBtn').addEventListener('click', function () { switchTab('settings'); });
  }

  /* ---------- 初始化 ---------- */
  renderUser();
  bind();
  loadItems();
})();
