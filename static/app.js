(function () {
  'use strict';
  var IS_ADMIN = !!window.IS_ADMIN;
  var ROLE = (window.CURRENT_USER && window.CURRENT_USER.role) || 'viewer';
  var IS_ADMIN = ROLE === 'admin';
  var IS_KEEPER = ROLE === 'keeper';
  var IS_CASHIER = ROLE === 'cashier';
  var CAN_MANAGE = IS_ADMIN || IS_KEEPER;   // 可入库、管理出库单、扣库
  var CAN_REVIEW = IS_ADMIN;                 // 结算审核仅管理员
  var CAN_DEDUCT = IS_ADMIN || IS_KEEPER;    // 扣库：管理员或库管员
  var CAN_SETTLE = IS_ADMIN || IS_CASHIER;  // 可录入退回数量与费用结算
  var ROLE_TEXT = { admin: '管理员', keeper: '库管员', cashier: '结算员', viewer: '只读' };
  var STATUS_TEXT = { open: '待结算', pending: '待审核', approved: '待扣库', rejected: '已驳回', settled: '已完成' };
  var CATEGORIES = window.CATEGORIES || [];
  var $ = function (id) { return document.getElementById(id); };

  var state = {
    items: [],
    keyword: '',
    category: '',
    currentTab: 'stock',
    stockType: 'in',
    stockItemId: null,
    stockPhotos: [],
    itemPhoto: '',
    expireOnly: false,
    lowOnly: false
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
  function fmtMoney(n) {
    n = Number(n || 0);
    return n.toFixed(2);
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

  /* ---------- 商品照片：缩略图 / 大图 / 大图查看器（出入库、盘点核对） ---------- */
  function prodThumbHtml(photo, name) {
    if (photo) {
      return '<button type="button" class="prod-thumb" data-zoom="' + esc(photo) + '" data-zoom-cap="' +
        esc(name || '') + '" title="点击查看大图"><img src="' + esc(photo) + '" alt="商品照片" loading="lazy"></button>';
    }
    return '<div class="prod-thumb placeholder" title="暂无商品照片">' + icon('stock') + '</div>';
  }
  function bigPhotoHtml(photo, name, emptyText) {
    if (photo) {
      return '<button type="button" class="stock-photo" data-zoom="' + esc(photo) + '" data-zoom-cap="' +
        esc(name || '') + '"><img src="' + esc(photo) + '" alt="商品照片"><span class="sp-hint">点击看大图</span></button>';
    }
    return '<div class="stock-photo placeholder">' + icon('camera') + '<span>' +
      esc(emptyText || '暂无商品照片') + '</span></div>';
  }
  function openPhotoViewer(src, cap) {
    $('photoViewerImg').src = src;
    $('photoViewerCap').textContent = cap || '';
    var v = $('photoViewer');
    v.classList.add('show');
    v.setAttribute('aria-hidden', 'false');
  }
  function closePhotoViewer() {
    var v = $('photoViewer');
    v.classList.remove('show');
    v.setAttribute('aria-hidden', 'true');
    $('photoViewerImg').removeAttribute('src');
  }

  /* ---------- 用户栏 ---------- */
  function renderUser() {
    $('userName').textContent = window.CURRENT_USER.username;
    $('userRole').textContent = ROLE_TEXT[ROLE] || ROLE;
    $('stockToolbar').style.display = CAN_MANAGE ? 'flex' : 'none';
    $('newOrderBtn').style.display = CAN_MANAGE ? 'inline-flex' : 'none';
    $('reportBtn').style.display = CAN_SETTLE ? 'inline-flex' : 'none';
    $('clearRecordsBtn').style.display = IS_ADMIN ? 'inline-flex' : 'none';
    // 各角色可见的底部入口（DOM 顺序：出库单 / 补贴 / 盘点 / 库存 / 餐具 / 记录 / 设置）
    var allowed = {
      admin: ['orders', 'overtime', 'stocktake', 'stock', 'tableware', 'records', 'settings'],
      keeper: ['orders', 'stocktake', 'stock', 'records', 'settings'],
      cashier: ['orders', 'overtime', 'tableware', 'stocktake', 'settings'],
      viewer: ['orders', 'stock', 'records', 'settings']
    }[ROLE] || ['orders', 'stock', 'records', 'settings'];
    Array.prototype.forEach.call(document.querySelectorAll('.nav-item'), function (n) {
      var t = n.getAttribute('data-tab');
      n.style.display = allowed.indexOf(t) >= 0 ? '' : 'none';
    });
    var nav = document.querySelector('.bottom-nav');
    if (nav) nav.classList.toggle('nav-7', allowed.length >= 7);
    if (IS_ADMIN) $('stKindBar').style.display = 'flex';
  }

  /* ---------- 分类栏 ---------- */
  function renderCategoryBar() {
    // 分类栏取消“全部”：只列具体分类，默认选中第一个
    var cats = CATEGORIES.slice();
    // 补充数据中出现的自定义分类
    state.items.forEach(function (it) {
      if (it.category && cats.indexOf(it.category) < 0) cats.push(it.category);
    });
    var unique = cats.filter(function (c, i) { return cats.indexOf(c) === i; });
    if (!state.category || unique.indexOf(state.category) < 0) {
      state.category = unique.length ? unique[0] : '';
    }
    $('categoryBar').innerHTML = unique.map(function (c) {
      var active = state.category === c ? ' active' : '';
      return '<button class="cat-chip' + active + '" data-cat="' + esc(c) + '">' + esc(c) + '</button>';
    }).join('');
  }

  /* ---------- 统计 ---------- */
  var lastStats = null;
  function applyStats(s) {
    if (!s) return;
    lastStats = s;
    $('statSku').textContent = s.total_sku;
    $('statQty').textContent = fmtNum(s.total_qty);
    $('statLow').textContent = s.low_count;
    if (!(s.low_count > 0)) state.lowOnly = false;
    if (!(s.expire_count > 0)) state.expireOnly = false;
    updateLowUI();
    updateExpireUI();
  }
  function updateLowUI() {
    var s = lastStats || {};
    var card = $('statLowCard');
    card.classList.toggle('alert', (s.low_count || 0) > 0);
    card.classList.toggle('active', (s.low_count || 0) > 0 && !!state.lowOnly);
  }
  function toggleLowOnly() {
    if (!lastStats || !(lastStats.low_count > 0)) return;
    state.lowOnly = !state.lowOnly;
    updateLowUI();
    renderList();
  }
  function updateExpireUI() {
    var s = lastStats || {};
    var n = s.expire_count || 0;
    var card = $('statExpireCard');
    $('statExpire').textContent = n;
    card.classList.toggle('alert', n > 0);
    card.classList.toggle('active', n > 0 && !!state.expireOnly);
    var banner = $('expireBanner');
    var expired = s.expired_count || 0;
    if (n > 0 && expired > 0) {
      banner.style.display = 'flex';
      banner.classList.toggle('active', !!state.expireOnly);
      banner.innerHTML = icon('clock') + '<span>其中已过期 ' + expired + ' 项' +
        (state.expireOnly ? ' · 点击查看全部' : ' · 点击只看临期 / 过期') + '</span>';
    } else {
      banner.style.display = 'none';
    }
  }
  function toggleExpireOnly() {
    if (!lastStats || !(lastStats.expire_count > 0)) return;
    state.expireOnly = !state.expireOnly;
    updateExpireUI();
    renderList();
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
      if (state.expireOnly && !it.near_expire) return false;
      if (state.lowOnly && !it.low) return false;
      if (cat && it.category !== cat) return false;
      if (!kw) return true;
      var hay = ((it.name || '') + ' ' + (it.spec || '') + ' ' + (it.location || '') + ' ' + (it.category || '')).toLowerCase();
      return hay.indexOf(kw) >= 0;
    });
    var hasFilter = kw || cat || state.expireOnly || state.lowOnly;
    if (!items.length) {
      $('emptyState').style.display = 'block';
      $('emptySub').textContent = hasFilter ? '该条件下没有酒水，换个分类或关键词试试' : (CAN_MANAGE ? '点上方“添加酒水”添加第一款酒水' : '请联系管理员添加');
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
      var expTag = '';
      if (it.expired) expTag = '<span class="tag expire-tag expired">已过期 ' + Math.abs(it.days_left) + ' 天</span>';
      else if (it.near_expire) expTag = '<span class="tag expire-tag">' + (it.days_left === 0 ? '今天到期' : '临期 ' + it.days_left + ' 天') + '</span>';
      var thumb = it.photo
        ? '<a class="item-thumb" href="' + esc(it.photo) + '" target="_blank" rel="noopener"><img src="' + esc(it.photo) + '" alt="商品照片" loading="lazy"></a>'
        : '<div class="item-thumb placeholder">' + icon('stock') + '</div>';
      var actions = '';
      if (CAN_MANAGE) {
        // 出库一律走「出库单」，库存卡片保留入库；管理员和库管员均可编辑
        actions = '<div class="item-actions">' +
          '<button class="act-in" data-act="in" data-id="' + it.id + '">' + icon('up') + '入库</button>' +
          '<button class="act-edit" data-act="edit" data-id="' + it.id + '">' + icon('edit') + '编辑</button>' +
          '</div>';
      }
      return '<div class="item-card' + (it.low ? ' low' : '') + (it.near_expire ? ' near-expire' : '') + '">' +
        '<div class="item-top">' +
          thumb +
          '<div class="item-main">' +
            '<div class="item-name">' + esc(it.name) + '</div>' +
            '<div class="item-meta">' + meta.join('') + lowTag + expTag + '</div>' +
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
    $('deleteBtn').style.display = (item && IS_ADMIN) ? 'block' : 'none';
    fillCategorySelect();
    state.itemPhoto = (item && item.photo) || '';
    renderItemPhoto();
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
      $('f_prod_date').value = item.production_date || '';
      $('f_shelf_days').value = item.shelf_days || 0;
      $('f_warn_days').value = item.warn_days || 0;
    } else {
      $('editForm').reset();
      $('editId').value = '';
      $('f_unit').value = '瓶';
      $('f_threshold').value = '5';
      $('f_prod_date').value = '';
      $('f_shelf_days').value = '0';
      $('f_warn_days').value = '0';
    }
    openModal('editModal');
  }

  function renderItemPhoto() {
    var box = $('itemPhotoBox');
    var html = '';
    if (state.itemPhoto) {
      html += '<div class="ph-item"><img src="' + esc(state.itemPhoto) + '" alt="商品照片">' +
        '<button type="button" class="ph-del" id="itemPhotoDel">✕</button></div>';
    }
    html += '<button type="button" class="ph-add" id="itemPhotoAdd">' + icon('camera') +
      '<span>' + (state.itemPhoto ? '更换照片' : '拍照/选图') + '</span></button>';
    box.innerHTML = html;
    $('itemPhotoAdd').addEventListener('click', function () { $('itemPhotoInput').click(); });
    var del = $('itemPhotoDel');
    if (del) del.addEventListener('click', function () { state.itemPhoto = ''; renderItemPhoto(); });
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
      location: $('f_location').value.trim(),
      photo: state.itemPhoto || '',
      production_date: $('f_prod_date').value || '',
      shelf_days: $('f_shelf_days').value || '0',
      warn_days: $('f_warn_days').value || '0'
    };
    if (!payload.name) { toast('请填写名称'); return; }
    if (!/^\d+$/.test(String(payload.quantity).trim()) || !/^\d+$/.test(String(payload.low_stock_threshold).trim())) {
      toast('当前数量、低库存阈值必须为整数'); return;
    }
    if (!/^\d+$/.test(String(payload.shelf_days).trim()) || !/^\d+$/.test(String(payload.warn_days).trim())) {
      toast('保质期天数、临期提醒天数必须为整数'); return;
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
    $('stockTarget').innerHTML = bigPhotoHtml(item.photo, item.name, '暂无商品照片，可在“编辑”里补拍，方便入库时核对实物') +
      '<div class="st-name">' + esc(item.name) + '</div>' +
      '<div class="st-cur">当前库存：' + fmtNum(item.quantity) + ' ' + esc(item.unit) + '　|　阈值：' + fmtNum(item.low_stock_threshold) + '</div>' +
      '<div class="st-check-hint">请核对实物与上方照片是否为同一款酒水</div>';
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
    if (IS_CASHIER && (tab === 'stock' || tab === 'records')) tab = 'orders';
    state.currentTab = tab;
    Array.prototype.forEach.call(document.querySelectorAll('.nav-item'), function (n) {
      n.classList.toggle('active', n.getAttribute('data-tab') === tab);
    });
    var showStock = tab === 'stock';
    $('statsGrid').parentNode.style.display = showStock ? 'block' : 'none';
    document.querySelector('.filter-wrap').style.display = showStock ? 'block' : 'none';
    $('listWrap').style.display = showStock ? 'block' : 'none';
    $('stockToolbar').style.display = (showStock && CAN_MANAGE) ? 'flex' : 'none';
    $('ordersPanel').style.display = tab === 'orders' ? 'block' : 'none';
    $('overtimePanel').style.display = tab === 'overtime' ? 'block' : 'none';
    $('stocktakePanel').style.display = tab === 'stocktake' ? 'block' : 'none';
    $('tablewarePanel').style.display = tab === 'tableware' ? 'block' : 'none';
    $('recordsPanel').style.display = tab === 'records' ? 'block' : 'none';
    $('settingsPanel').style.display = tab === 'settings' ? 'block' : 'none';
    if (tab === 'orders') { if (orderState.orders.length) renderOrders(); loadOrders(); }
    if (tab === 'stock' && !state.items.length) loadItems();
    if (tab === 'overtime') {
      $('otMonth').value = otState.month;
      loadOvertime();
      loadOtPersons();
      renderOtSubTab();
    }
    if (tab === 'stocktake') {
      if (IS_CASHIER) stockState.kind = 'tableware';
      else if (!IS_ADMIN) stockState.kind = 'liquor';
      syncStKindBar();
      loadStocktakes();
    }
    if (tab === 'tableware') loadTableware();
    if (tab === 'settings') loadAppUpdate();
    if (tab === 'records') {
      if (recordsCache.length) renderRecords(recordsCache);
      loadRecords();
      if (IS_ADMIN) loadPendingRequests();
    }
    if (tab === 'settings') loadUsers();
    window.scrollTo(0, 0);
  }

  /* ================= 临时出库单 / 费用结算 / 审核 ================= */
  var ROOMS = ['北戴河', '山海关', '天马', '青龙', '夷齐', '15楼', '其他'];
  var RETIRED_ROOMS = ['牡丹厅'];  // 已废弃厅房：仅从候选项移除，历史单据保留
  var MAX_PHOTOS = 4;
  var ACTION_TEXT = { submit: '提交结算', resubmit: '重新提交', reject: '审核驳回', approve: '管理员审核通过', append: '经手人追加酒水', deduct: '库管员扣库' };

  var orderState = {
    status: 'open',
    date: '',
    roomFilter: '',
    orders: [],
    allItems: [],        // 库存全部条目（用于下拉）
    editRows: [],        // 编辑单据的明细行 [{item_id, category, out_qty}]
    room: '',            // 当前勾选的厅房
    signature: null,     // 已保存的签字图片地址（编辑时）
    signDrawn: false,    // 本次是否新签了字
    photos: [],          // 建单照片（已保存地址 或 新图 dataURL）
    settleOrder: null,   // 当前结算单据
    settleQty: {},       // 明细id -> 退回数量
    settlePhotos: [],    // 结算现场照片
    feeStandard: '',     // 餐标（元/人），默认空
    feeHeadcount: '',    // 用餐人数，默认空
    feeOthers: [],       // 其他费用 [{name, amount}]
    billingType: '',     // 结算类型：挂账/免单/内部/现金/扫码
    reviewOrder: null,
    deductOrder: null,
    appendOrder: null,   // 当前追加的单据
    appendRows: [],      // 追加明细行
    metaUnits: [],
    metaRooms: [],
    metaLastItems: [],
    metaLoaded: false
  };

  var sign = { ctx: null, drawing: false, hasInk: false, bound: false };
  var appendSign = { ctx: null, drawing: false, hasInk: false, bound: false };

  function todayStr() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }

  /* ---------- 快捷选项（用餐单位 / 厅房） ---------- */
  function loadMeta(force) {
    if (orderState.metaLoaded && !force) return Promise.resolve();
    return api('/api/temp-orders/meta').then(function (res) {
      orderState.metaLoaded = true;
      orderState.metaUnits = res.meal_units || [];
      orderState.metaRooms = res.rooms || [];
      orderState.metaLastItems = res.last_items || [];
      renderOrderRoomFilter();
      renderUnitChips();
    }).catch(function () { /* 静默 */ });
  }

  function renderOrderRoomFilter() {
    var sel = $('orderRoomFilter');
    if (!sel) return;
    var cur = sel.value;
    var rooms = ROOMS.filter(function (r) { return r !== '其他'; });
    orderState.metaRooms.forEach(function (r) {
    if (RETIRED_ROOMS.indexOf(r) < 0 && rooms.indexOf(r) < 0) rooms.push(r);
  });
    sel.innerHTML = '<option value="">全部厅房</option>' + rooms.map(function (r) {
      return '<option value="' + esc(r) + '">' + esc(r) + '</option>';
    }).join('');
    sel.value = cur;
  }

  function renderUnitChips() {
    var box = $('oe_unitChips');
    var input = $('oe_mealUnit');
    if (!box || !input) return;
    var units = orderState.metaUnits || [];
    var dl = $('oe_unitList');
    if (dl) dl.innerHTML = units.map(function (u) { return '<option value="' + esc(u) + '"></option>'; }).join('');
    if (!units.length) { box.innerHTML = ''; box.style.display = 'none'; return; }
    box.style.display = 'flex';
    var cur = (input.value || '').trim();
    box.innerHTML = units.slice(0, 8).map(function (u) {
      return '<button type="button" class="sel-chip' + (u === cur ? ' active' : '') + '" data-unit="' + esc(u) + '">' + esc(u) + '</button>';
    }).join('');
    Array.prototype.forEach.call(box.querySelectorAll('.sel-chip'), function (b) {
      b.addEventListener('click', function () {
        input.value = b.getAttribute('data-unit');
        renderUnitChips();
      });
    });
  }

  /* ---------- 单据列表 ---------- */
  var UNFINISHED_STATUS = { open: true, pending: true, approved: true, rejected: true };
  function syncOrderDateFilter() {
    // 待结算 / 待审核 / 待扣库 / 已驳回：不提供日期筛选，默认显示全部未完成任务
    var hide = !!UNFINISHED_STATUS[orderState.status];
    var el = $('orderDateFilter');
    if (el) {
      el.style.display = hide ? 'none' : '';
      if (hide) { el.value = ''; orderState.date = ''; }
    }
  }

  function loadOrders() {
    var box = $('orderList');
    if (!orderState.orders.length) box.innerHTML = '<div class="loading">加载中…</div>';
    var qs = 'status=' + encodeURIComponent(orderState.status);
    if (orderState.date && !UNFINISHED_STATUS[orderState.status]) qs += '&date=' + encodeURIComponent(orderState.date);
    if (orderState.roomFilter) qs += '&room=' + encodeURIComponent(orderState.roomFilter);
    syncOrderDateFilter();
    return api('/api/temp-orders?' + qs).then(function (res) {
      orderState.orders = res.orders || [];
      renderOrders();
    }).catch(function (e) { box.innerHTML = '<div class="empty-state">' + esc(e.message) + '</div>'; });
  }

  function orderHint(o) {
    var st = o.status;
    if (st === 'open') {
      if (CAN_SETTLE) return '点击进入费用结算 →';
      if (CAN_MANAGE) return '等待结算员录入费用';
      return '';
    }
    if (st === 'pending') {
      if (CAN_REVIEW) return '点击审核结算 →';
      return '等待管理员审核';
    }
    if (st === 'approved') {
      if (CAN_DEDUCT) return '管理员已审核通过，点击扣库处理 →';
      return '等待库管员扣库';
    }
    if (st === 'rejected') {
      if (CAN_SETTLE) return '已驳回：' + (o.review_note || '') + '，点击修改重提 →';
      return '已驳回，等待结算员修改';
    }
    return '';
  }

  function renderOrders() {
    var box = $('orderList');
    if (!orderState.orders.length) {
      var label = orderState.status === 'open' ? '暂无待结算单据' :
                  orderState.status === 'pending' ? '暂无待审核单据' :
                  orderState.status === 'approved' ? '暂无待扣库单据' :
                  orderState.status === 'rejected' ? '暂无已驳回单据' :
                  orderState.status === 'settled' ? '暂无已完成单据' : '暂无单据';
      var sub = '';
      if (orderState.status === 'open' && CAN_MANAGE) sub = '点上方“新建单据”开始';
      if (orderState.status === 'pending' && CAN_REVIEW) sub = '结算员提交后会自动出现在这里';
      if (orderState.status === 'approved' && CAN_DEDUCT) sub = '管理员审核通过的单据会自动转到这里，等待扣库';
      box.innerHTML = '<div class="empty-state"><svg class="empty-icon"><use href="#i-orders"></use></svg><p>' + label + '</p>' +
        '<p class="empty-sub">' + sub + '</p></div>';
      return;
    }
    box.innerHTML = orderState.orders.map(function (o) {
      var st = o.status || 'open';
      var preview = (o.items || []).slice(0, 4).map(function (i) {
        return esc(i.item_name) + ' ×' + fmtNum(i.out_qty);
      }).join('、');
      if ((o.items || []).length > 4) preview += ' 等';
      // 用餐日期（时间戳）紧跟厅房名后，同等字号；其余信息在下方小字
      var subParts = [];
      if (o.meal_unit) subParts.push('单位 ' + esc(o.meal_unit));
      subParts.push(o.signature ? '使用人已签' : ('使用人 ' + esc(o.user_name || '—')));
      if (st !== 'open' && o.cashier_name) subParts.push('结算员 ' + esc(o.cashier_name));
      if (st === 'settled' && o.deducted_by) subParts.push('扣库 ' + esc(o.deducted_by));
      if ((o.photos || []).length) subParts.push('酒水照片 ' + o.photos.length);
      if (st !== 'open' && (o.settle_photos || []).length) subParts.push('结算照片 ' + o.settle_photos.length);
      var hint = orderHint(o);
      return '<div class="order-card ' + st + '" data-oid="' + o.id + '">' +
        '<div class="order-top">' +
          '<div class="order-title-wrap">' +
            '<div class="order-room">' + esc(o.room_name) +
              '<span class="order-ts">' + esc(o.bill_date) + '</span></div>' +
            '<div class="order-date">' + subParts.join(' · ') + '</div>' +
          '</div>' +
          '<span class="order-status ' + st + '">' + (STATUS_TEXT[st] || st) + '</span>' +
        '</div>' +
        '<div class="order-meta"><span>品种 <b>' + o.item_count + '</b></span>' +
          '<span>出库合计 <b>' + fmtNum(o.total_out) + '</b></span>' +
          (st !== 'open' ? '<span>实用 <b>' + fmtNum(o.total_used) + '</b></span>' : '') +
          (o.total_fee > 0 ? '<span>总费用 <b>¥' + fmtMoney(o.total_fee) + '</b></span>' : '') +
          (o.billing_type ? '<span class="bill-tag">' + esc(o.billing_type) + '</span>' : '') +
          (o.note ? '<span>备注 ' + esc(o.note) + '</span>' : '') + '</div>' +
        '<div class="order-preview">' + (preview || '（无明细）') + '</div>' +
        (hint ? '<div class="order-hint">' + esc(hint) + '</div>' : '') +
      '</div>';
    }).join('');
    Array.prototype.forEach.call(box.querySelectorAll('.order-card'), function (card) {
      card.addEventListener('click', function () {
        openOrderDetail(parseInt(card.getAttribute('data-oid'), 10));
      });
    });
  }

  /* ---------- 详情辅助 ---------- */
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

  function feeSummaryHtml(o) {
    if (o.status === 'open') return '';
    var hasFee = o.billing_type || o.total_fee || o.wine_fee || o.meal_fee || o.other_fee;
    if (!hasFee) return '';
    var others = (o.other_fees || []).map(function (f) {
      return esc(f.name) + ' ¥' + fmtMoney(f.amount);
    });
    return '<div class="fee-card">' +
      '<div class="fee-card-title">费用构成</div>' +
      '<div class="fee-line"><span>酒水费用</span><b>¥' + fmtMoney(o.wine_fee) + '</b></div>' +
      '<div class="fee-line"><span>餐费' + (o.headcount ? '（¥' + fmtMoney(o.meal_standard) + ' × ' + o.headcount + '人）' : '') + '</span><b>¥' + fmtMoney(o.meal_fee) + '</b></div>' +
      '<div class="fee-line"><span>其他费用' + (others.length ? '（' + others.join('、') + '）' : '') + '</span><b>¥' + fmtMoney(o.other_fee) + '</b></div>' +
      '<div class="fee-line total"><span>总费用</span><b>¥' + fmtMoney(o.total_fee) + '</b></div>' +
      (o.billing_type ? '<div class="fee-tags"><span class="bill-tag">' + esc(o.billing_type) + '</span></div>' : '') +
      '</div>';
  }

  function logsHtml(o) {
    if (!o.logs || !o.logs.length) return '';
    return '<div class="detail-photos-title">操作日志</div><div class="log-list">' + o.logs.map(function (l) {
      return '<div class="log-item"><div class="log-head"><b>' + (ACTION_TEXT[l.action] || esc(l.action)) + '</b> · ' +
        esc(l.operator) + '（' + (ROLE_TEXT[l.role] || esc(l.role)) + '）<span>' + esc(l.created_at) + '</span></div>' +
        (l.note ? '<div class="log-note">' + esc(l.note) + '</div>' : '') + '</div>';
    }).join('') + '</div>';
  }

  function openOrderDetail(oid) {
    api('/api/temp-orders/' + oid).then(function (res) {
      var o = res.order;
      var st = o.status || 'open';
      var isOpen = st === 'open';
      $('orderDetailTitle').textContent = o.room_name + ' ' + o.bill_date + ' · 出库单';
      var rows = o.items.map(function (i) {
        var price = Number(i.sale_price || 0);
        var nameCell = '<td class="name"><div class="td-prod">' + prodThumbHtml(i.photo, i.item_name) +
          '<span>' + esc(i.item_name) + '</span></div></td>';
        if (isOpen) {
          return '<tr>' + nameCell + '<td>' + fmtNum(i.out_qty) + '</td><td>' + fmtMoney(price) + '</td></tr>';
        }
        return '<tr>' +
          nameCell +
          '<td>' + fmtNum(i.out_qty) + '</td>' +
          '<td>' + fmtNum(i.return_qty) + '</td>' +
          '<td class="used">' + fmtNum(i.used_qty) + '</td>' +
          '<td>' + fmtMoney(i.used_qty * price) + '</td>' +
          '</tr>';
      }).join('');
      var thead = isOpen
        ? '<tr><th style="text-align:left">品名</th><th>出库</th><th>售价</th></tr>'
        : '<tr><th style="text-align:left">品名</th><th>出库</th><th>退回</th><th>实用</th><th>金额</th></tr>';
      var html = '<div class="detail-head">' +
        '<div class="dh-room">' + esc(o.room_name) +
          '<span class="order-ts">' + esc(o.bill_date) + '</span></div>' +
        '<div class="dh-grid">' +
          '<div>状态：' + (STATUS_TEXT[st] || st) + '</div>' +
          (o.meal_unit ? '<div>用餐单位：' + esc(o.meal_unit) + '</div>' : '') +
          '<div>开单人：' + esc(o.operator) + '</div>' +
          (st !== 'open' ? '<div>结算员：' + esc(o.cashier_name || '—') + '</div>' : '') +
          (o.settle_no ? '<div>结算单号：' + esc(o.settle_no) + '</div>' : '') +
          (o.submitted_at ? '<div>提交时间：' + esc(o.submitted_at) + '</div>' : '') +
          (o.reviewed_by ? '<div>审核人（管理员）：' + esc(o.reviewed_by) + '</div>' : '') +
          (o.reviewed_at ? '<div>审核时间：' + esc(o.reviewed_at) + '</div>' : '') +
          (o.deducted_by ? '<div>扣库人：' + esc(o.deducted_by) + '</div>' : '') +
          (st === 'settled' && o.settled_at ? '<div>扣库完成：' + esc(o.settled_at) + '</div>' : '') +
          (o.note ? '<div style="grid-column:1/-1">备注：' + esc(o.note) + '</div>' : '') +
          (st === 'rejected' && o.review_note ? '<div class="reject-line" style="grid-column:1/-1">驳回原因：' + esc(o.review_note) + '</div>' : '') +
        '</div>' +
        '<div class="dh-sign"><span>使用人签字：</span>' + signHtml(o) + '</div>' +
        '</div>' +
        '<table class="detail-table"><thead>' + thead + '</thead><tbody>' + rows + '</tbody></table>';
      if (!isOpen) {
        html += '<div class="detail-foot">本餐实际使用量合计 <b>' + fmtNum(o.total_used) + '</b></div>';
      }
      html += feeSummaryHtml(o);
      // 追加酒水记录（经手人独立签字留痕）
      if ((o.appends || []).length) {
        html += '<div class="detail-photos-title">追加酒水记录（' + o.appends.length + ' 次）</div>';
        html += o.appends.map(function (a, ai) {
          var rows = (a.items || []).map(function (it) {
            return '<tr><td class="name">' + esc(it.item_name) + '</td><td>' + fmtNum(it.out_qty) + '</td></tr>';
          }).join('');
          return '<div class="append-record">' +
            '<div class="ap-head">第 ' + (ai + 1) + ' 次 · 经手人 ' + esc(a.operator) +
              '（' + esc(a.role || '—') + '）<span>' + esc(a.created_at) + '</span></div>' +
            (a.note ? '<div class="ap-note">备注：' + esc(a.note) + '</div>' : '') +
            '<table class="detail-table"><thead><tr><th style="text-align:left">追加酒水</th><th>数量</th></tr></thead><tbody>' + rows + '</tbody></table>' +
            (a.signature ? '<div class="ap-sign"><span>经手人签字：</span><img class="sign-img small" src="' + esc(a.signature) + '" alt="追加经手人签字"></div>' : '') +
            '</div>';
        }).join('');
      }
      if ((o.photos || []).length) {
        html += '<div class="detail-photos-title">酒水照片</div>' + photoGridHtml(o.photos);
      }
      if (!isOpen && (o.settle_photos || []).length) {
        html += '<div class="detail-photos-title">结算现场照片</div>' + photoGridHtml(o.settle_photos);
      }
      html += logsHtml(o);
      $('orderDetailBody').innerHTML = html;

      var btns = [];
      if (st === 'open') {
        if (IS_ADMIN) btns.push('<button class="btn btn-ghost" id="odDelete">删除</button>');
        if (CAN_MANAGE) btns.push('<button class="btn btn-ghost" id="odEdit">编辑</button>');
        if (CAN_SETTLE) btns.push('<button class="btn btn-primary" id="odSettle">费用结算</button>');
      } else if (st === 'rejected') {
        if (CAN_SETTLE) btns.push('<button class="btn btn-primary" id="odSettle">修改并重新提交</button>');
      } else if (st === 'pending') {
        if (CAN_REVIEW) btns.push('<button class="btn btn-primary" id="odReview">审核结算</button>');
      } else if (st === 'approved') {
        if (CAN_DEDUCT) btns.push('<button class="btn btn-ghost" id="odAppend">追加酒水</button>');
        if (CAN_DEDUCT) btns.push('<button class="btn btn-primary" id="odDeduct">扣库处理</button>');
      }
      var hasPrimary = btns.some(function (b) { return b.indexOf('btn-primary') >= 0; });
      if (!hasPrimary) btns.unshift('<button class="btn btn-ghost" data-close="orderDetailModal">关闭</button>');
      $('orderDetailFoot').innerHTML = btns.join('');

      if ($('odSettle')) {
        $('odSettle').addEventListener('click', function () { closeModal('orderDetailModal'); openSettle(o); });
      }
      if ($('odReview')) {
        $('odReview').addEventListener('click', function () { closeModal('orderDetailModal'); openReview(o); });
      }
      if ($('odAppend')) {
        $('odAppend').addEventListener('click', function () { closeModal('orderDetailModal'); openAppend(o); });
      }
      if ($('odDeduct')) {
        $('odDeduct').addEventListener('click', function () { closeModal('orderDetailModal'); openDeduct(o); });
      }
      if ($('odEdit')) {
        $('odEdit').addEventListener('click', function () { closeModal('orderDetailModal'); openOrderEdit(o); });
      }
      if ($('odDelete')) {
        $('odDelete').addEventListener('click', function () {
          if (!confirm('确定删除这张待结算单据？')) return;
          api('/api/temp-orders/' + o.id, { method: 'DELETE' }).then(function () {
            closeModal('orderDetailModal'); toast('已删除'); loadOrders();
          }).catch(function (e) { toast(e.message); });
        });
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
    Promise.all([ensureAllItems(), loadMeta()]).then(function () {
      if (order) {
        $('orderEditTitle').textContent = '编辑出库单';
        $('oe_id').value = order.id;
        $('oe_date').value = order.bill_date;
        $('oe_note').value = order.note || '';
        $('oe_mealUnit').value = order.meal_unit || '';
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
        $('oe_mealUnit').value = '';
        orderState.room = '';
        orderState.signature = null;
        orderState.signDrawn = false;
        orderState.photos = [];
        // 新建出库单：自动复制上一单的出库明细
        orderState.editRows = (orderState.metaLastItems || []).map(function (li) {
          var it = orderState.allItems.find(function (x) { return x.id === li.item_id; });
          if (!it) return null;
          return { item_id: it.id, category: it.category, out_qty: Math.floor(Number(li.out_qty || 0)) || 1, unit: it.unit };
        }).filter(Boolean);
      }
      renderRoomChips();
      renderUnitChips();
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
    var meal_unit = $('oe_mealUnit').value.trim();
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
      meal_unit: meal_unit,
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
      orderState.metaLoaded = false;
      loadMeta(true);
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
        var selItem = orderState.allItems.find(function (x) { return x.id === r.item_id; });
        if (!selItem) {
          selItem = orderState.allItems.find(function (x) { return x.category === r.category; });
          if (selItem) r.item_id = selItem.id;
        }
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
          var it = orderState.allItems.find(function (x) { return x.id === orderState.editRows[idx].item_id; });
          if (it) orderState.editRows[idx].unit = it.unit;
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

  /* ---------- 费用结算（结算员 / 管理员） ---------- */
  function openSettle(order) {
    var rejected = order.status === 'rejected';
    orderState.settleOrder = order;
    orderState.settleQty = {};
    orderState.settlePhotos = rejected ? (order.settle_photos || []).slice() : [];
    // 餐标 / 用餐人数默认留空，不显示 0
    orderState.feeStandard = Number(order.meal_standard || 0) > 0 ? Number(order.meal_standard) : '';
    orderState.feeHeadcount = parseInt(order.headcount || 0, 10) > 0 ? parseInt(order.headcount, 10) : '';
    orderState.feeOthers = (order.other_fees || []).map(function (f) {
      return { name: f.name || '', amount: Number(f.amount) === 0 ? '' : f.amount };
    });
    orderState.billingType = order.billing_type || '';
    $('settleTitle').textContent = rejected ? '费用结算（修改重提）' : '费用结算';
    $('settleInfo').innerHTML = '<div class="si-room">' + esc(order.room_name) +
      '<span class="order-ts">' + esc(order.bill_date) + '</span></div>' +
      '<div style="color:var(--text-2);margin-top:4px">' +
      (order.meal_unit ? '用餐单位：' + esc(order.meal_unit) : '') +
      (order.settle_no ? (order.meal_unit ? ' · ' : '') + '结算单号：' + esc(order.settle_no) : '') + '</div>' +
      (order.signature ? '<div class="si-sign"><span>使用人签字：</span><img class="sign-img small" src="' + esc(order.signature) + '" alt="使用人签名"></div>' : '');
    if (rejected && order.review_note) {
      $('settleTip').innerHTML = '<span class="reject-note">驳回原因：' + esc(order.review_note) + '</span> 请修改后重新提交审核。';
    } else {
      $('settleTip').textContent = '请填写每项实际退回数量、餐费与其他费用，系统按售价自动核算；提交后由管理员审核，审核通过后转库管员扣库。';
    }
    $('settleRows').innerHTML = order.items.map(function (i) {
      var ret = rejected ? Math.floor(Number(i.return_qty || 0)) : 0;
      orderState.settleQty[i.id] = ret;
      var price = Number(i.sale_price || 0);
      var used = i.out_qty - ret;
      return '<div class="settle-row" data-id="' + i.id + '" data-out="' + i.out_qty + '" data-price="' + price + '">' +
        '<div class="sr-photo">' + prodThumbHtml(i.photo, i.item_name) + '</div>' +
        '<div class="sr-main"><div class="sr-name">' + esc(i.item_name) + '</div>' +
        '<div class="sr-sub">出库 ' + fmtNum(i.out_qty) + ' ' + esc(i.unit) + ' · 售价 ¥' + fmtMoney(price) + '</div></div>' +
        '<div class="sr-used"><label>实用</label><b class="sr-used-val">' + fmtNum(used) + '</b><div class="sr-amt">¥' + fmtMoney(used * price) + '</div></div>' +
        '<div class="sr-return-line">' +
          '<span class="sr-return-label">退回数</span>' +
          '<input class="sr-return" type="number" step="1" min="0" inputmode="numeric" max="' + i.out_qty + '" placeholder="0" value="' + (ret > 0 ? ret : '') + '">' +
          '<div class="sr-qty-btns">' +
            '<button type="button" class="sr-adj" data-adj="-1">-1</button>' +
            '<button type="button" class="sr-adj sr-adj-clear" data-adj="clear">清空</button>' +
            '<button type="button" class="sr-adj" data-adj="1">+1</button>' +
            '<button type="button" class="sr-adj" data-adj="5">+5</button>' +
            '<button type="button" class="sr-adj" data-adj="10">+10</button>' +
          '</div>' +
        '</div>' +
      '</div>';
    }).join('');
    Array.prototype.forEach.call($('settleRows').querySelectorAll('.settle-row'), function (row) {
      var sid = parseInt(row.getAttribute('data-id'), 10);
      var outQty = parseFloat(row.getAttribute('data-out'));
      var price = parseFloat(row.getAttribute('data-price')) || 0;
      var input = row.querySelector('.sr-return');
      function paint(ret, syncInput) {
        orderState.settleQty[sid] = ret;
        if (syncInput) input.value = ret > 0 ? String(ret) : '';
        var used = outQty - ret;
        row.querySelector('.sr-used-val').textContent = fmtNum(used);
        row.querySelector('.sr-amt').textContent = '¥' + fmtMoney(used * price);
        updateSettleSummary();
      }
      function clampRet(val) {
        var ret = Math.floor(Number(val));
        if (!isFinite(ret) || ret < 0) ret = 0;
        if (ret > outQty) ret = outQty;
        return ret;
      }
      orderState.settleQty[sid] = clampRet(orderState.settleQty[sid] || 0);
      input.addEventListener('input', function () {
        if (input.value === '') { paint(0, false); return; }
        var ret = clampRet(input.value);
        if (String(ret) !== String(input.value) && Number(input.value) > outQty) input.value = String(ret);
        paint(ret, false);
      });
      input.addEventListener('blur', function () { input.value = (orderState.settleQty[sid] || 0) > 0 ? String(orderState.settleQty[sid]) : ''; });
      Array.prototype.forEach.call(row.querySelectorAll('.sr-adj'), function (b) {
        b.addEventListener('click', function () {
          var act = b.getAttribute('data-adj');
          var cur = orderState.settleQty[sid] || 0;
          var ret = act === 'clear' ? 0 : clampRet(cur + parseInt(act, 10));
          paint(ret, true);
        });
      });
    });
    $('fee_standard').value = orderState.feeStandard === '' ? '' : orderState.feeStandard;
    $('fee_headcount').value = orderState.feeHeadcount === '' ? '' : orderState.feeHeadcount;
    renderOtherFees();
    renderBillingChips();
    renderPhotos('stPhotos', orderState.settlePhotos);
    updateSettleSummary();
    openModal('settleModal');
  }

  function renderOtherFees() {
    var box = $('fee_others');
    if (!orderState.feeOthers.length) {
      box.innerHTML = '<div class="oe-empty">暂无其他费用，可点“添加”增加服务费、纸巾、茶位费等</div>';
      return;
    }
    box.innerHTML = orderState.feeOthers.map(function (f, i) {
      return '<div class="other-row" data-idx="' + i + '">' +
        '<input class="other-name field-input" placeholder="费用名称，如服务费" value="' + esc(f.name) + '">' +
        '<input class="other-amt field-input" type="number" step="0.01" min="0" inputmode="decimal" placeholder="金额" value="' + (f.amount === 0 || f.amount === '' ? '' : f.amount) + '">' +
        '<button type="button" class="other-del" title="移除">✕</button></div>';
    }).join('');
    Array.prototype.forEach.call(box.querySelectorAll('.other-row'), function (row) {
      var idx = parseInt(row.getAttribute('data-idx'), 10);
      var nameInput = row.querySelector('.other-name');
      var amtInput = row.querySelector('.other-amt');
      nameInput.addEventListener('input', function () {
        orderState.feeOthers[idx].name = nameInput.value;
      });
      amtInput.addEventListener('input', function () {
        orderState.feeOthers[idx].amount = amtInput.value;
        updateSettleSummary();
      });
      row.querySelector('.other-del').addEventListener('click', function () {
        orderState.feeOthers.splice(idx, 1);
        renderOtherFees();
        updateSettleSummary();
      });
    });
  }

  function renderBillingChips() {
    Array.prototype.forEach.call($('fee_billingChips').querySelectorAll('.sel-chip'), function (b) {
      b.classList.toggle('active', b.getAttribute('data-billing') === orderState.billingType);
    });
  }

  function updateSettleSummary() {
    var o = orderState.settleOrder;
    if (!o) return;
    var totalOut = 0, totalRet = 0, wineFee = 0;
    o.items.forEach(function (i) {
      totalOut += i.out_qty;
      var ret = orderState.settleQty[i.id] || 0;
      totalRet += ret;
      wineFee += (i.out_qty - ret) * (Number(i.sale_price) || 0);
    });
    var used = totalOut - totalRet;
    var std = Number(orderState.feeStandard) || 0;
    var hc = parseInt(orderState.feeHeadcount, 10) || 0;
    var mealFee = std * hc;
    var otherFee = 0;
    orderState.feeOthers.forEach(function (f) { otherFee += Number(f.amount) || 0; });
    var total = wineFee + mealFee + otherFee;
    $('fee_mealTotal').textContent = '¥' + fmtMoney(mealFee);
    $('fee_otherTotal').textContent = '¥' + fmtMoney(otherFee);
    $('settleSummary').innerHTML =
      '<div class="fee-line"><span>出库合计 ' + fmtNum(totalOut) + ' · 退回 ' + fmtNum(totalRet) + ' · 实用 ' + fmtNum(used) + '</span></div>' +
      '<div class="fee-line"><span>酒水费用</span><b>¥' + fmtMoney(wineFee) + '</b></div>' +
      '<div class="fee-line"><span>餐费</span><b>¥' + fmtMoney(mealFee) + '</b></div>' +
      '<div class="fee-line"><span>其他费用</span><b>¥' + fmtMoney(otherFee) + '</b></div>' +
      '<div class="fee-line total"><span>总费用</span><b>¥' + fmtMoney(total) + '</b></div>';
  }

  function confirmSettle() {
    var o = orderState.settleOrder;
    if (!orderState.billingType) { toast('请选择结算类型：挂账 / 免单 / 内部 / 现金 / 扫码'); return; }
    var stdRaw = $('fee_standard').value;
    var std = stdRaw === '' ? 0 : Number(stdRaw);
    if (!isFinite(std) || std < 0) { toast('餐标不能为负数'); return; }
    var hcRaw = $('fee_headcount').value;
    var hc = hcRaw === '' ? 0 : Number(hcRaw);
    if (!isFinite(hc) || hc < 0 || Math.floor(hc) !== hc) { toast('用餐人数必须是非负整数'); return; }
    var others = [];
    for (var i = 0; i < orderState.feeOthers.length; i++) {
      var f = orderState.feeOthers[i];
      var nm = String(f.name || '').trim();
      var amtRaw = f.amount;
      var amt = Number(amtRaw);
      if (!nm && (amtRaw === '' || amtRaw === null || amtRaw === undefined || amt === 0)) continue;
      if (!nm) { toast('第 ' + (i + 1) + ' 项其他费用未填名称'); return; }
      if (!isFinite(amt) || amt < 0) { toast('第 ' + (i + 1) + ' 项其他费用金额无效'); return; }
      others.push({ name: nm, amount: amt });
    }
    var returns = o.items.map(function (i) {
      return { id: i.id, return_qty: orderState.settleQty[i.id] || 0 };
    });
    api('/api/temp-orders/' + o.id + '/settlement', {
      method: 'POST',
      body: {
        returns: returns,
        meal_standard: std,
        headcount: hc,
        other_fees: others,
        billing_type: orderState.billingType,
        photos: orderState.settlePhotos
      }
    }).then(function () {
      closeModal('settleModal');
      toast('已提交管理员审核');
      loadOrders();
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------- 审核结算（管理员） / 扣库处理（库管员、管理员） ---------- */
  function settlementBodyHtml(order, tip) {
    var rows = order.items.map(function (i) {
      var price = Number(i.sale_price || 0);
      return '<tr>' +
        '<td class="name"><div class="td-prod">' + prodThumbHtml(i.photo, i.item_name) +
          '<span>' + esc(i.item_name) + '</span></div></td>' +
        '<td>' + fmtNum(i.out_qty) + '</td>' +
        '<td>' + fmtNum(i.return_qty) + '</td>' +
        '<td class="used">' + fmtNum(i.used_qty) + '</td>' +
        '<td>' + fmtMoney(price) + '</td>' +
        '<td>' + fmtMoney((i.used_qty || 0) * price) + '</td>' +
      '</tr>';
    }).join('');
    var others = (order.other_fees || []).map(function (f) {
      return esc(f.name) + ' ¥' + fmtMoney(f.amount);
    }).join('、');
    var html = '<div class="detail-head">' +
      '<div class="dh-room">' + esc(order.room_name) + '<span class="order-ts">' + esc(order.bill_date) + '</span></div>' +
      '<div class="dh-grid">' +
        '<div>用餐单位：' + esc(order.meal_unit || '—') + '</div>' +
        '<div>结算单号：' + esc(order.settle_no || '—') + '</div>' +
        '<div>结算员：' + esc(order.cashier_name || '—') + '</div>' +
        '<div>提交时间：' + esc(order.submitted_at || '—') + '</div>' +
        '<div>结算类型：' + esc(order.billing_type || '—') + '</div>' +
        (order.reviewed_by ? '<div>审核人（管理员）：' + esc(order.reviewed_by) + '</div>' : '') +
        (order.note ? '<div style="grid-column:1/-1">备注：' + esc(order.note) + '</div>' : '') +
      '</div>' +
      '<div class="dh-sign"><span>使用人签字：</span>' + signHtml(order) + '</div>' +
      '</div>' +
      '<div class="review-tip">' + tip + '</div>' +
      '<table class="detail-table"><thead><tr><th style="text-align:left">品名</th><th>出库数</th><th>退回数</th><th>实用量</th><th>售价</th><th>金额</th></tr></thead><tbody>' + rows + '</tbody></table>' +
      '<div class="fee-card">' +
        '<div class="fee-line"><span>酒水费用</span><b>¥' + fmtMoney(order.wine_fee) + '</b></div>' +
        '<div class="fee-line"><span>餐费' + (order.headcount ? '（¥' + fmtMoney(order.meal_standard) + ' × ' + order.headcount + '人）' : '') + '</span><b>¥' + fmtMoney(order.meal_fee) + '</b></div>' +
        '<div class="fee-line"><span>其他费用' + (others ? '（' + others + '）' : '') + '</span><b>¥' + fmtMoney(order.other_fee) + '</b></div>' +
        '<div class="fee-line total"><span>总费用</span><b>¥' + fmtMoney(order.total_fee) + '</b></div>' +
      '</div>';
    if ((order.photos || []).length) {
      html += '<div class="detail-photos-title">酒水照片</div>' + photoGridHtml(order.photos);
    }
    if ((order.settle_photos || []).length) {
      html += '<div class="detail-photos-title">结算现场照片</div>' + photoGridHtml(order.settle_photos);
    }
    return html;
  }

  function openReview(order) {
    orderState.reviewOrder = order;
    $('reviewBody').innerHTML = settlementBodyHtml(order,
      '请核对退回数量、费用与照片是否一致。审核通过后结算单转为正式出库单，转给库管员扣库（审核环节不扣库存）；驳回则退回结算员修改：') +
      '<div class="form-row" style="margin-top:14px"><label>审核意见（驳回时必填）</label>' +
      '<textarea id="rv_note" class="field-input" rows="2" placeholder="填写审核意见或驳回原因"></textarea></div>';
    openModal('reviewModal');
  }

  function submitReview(action) {
    var o = orderState.reviewOrder;
    if (!o) return;
    var note = ($('rv_note').value || '').trim();
    if (action === 'reject' && !note) { toast('请填写驳回原因'); return; }
    if (action === 'approve') {
      if (!confirm('确认审核通过？通过后结算单作为正式出库单转给库管员扣减库存（审核环节不扣库）。')) return;
    } else {
      if (!confirm('确认驳回该结算单？单据将退回结算员修改。')) return;
    }
    api('/api/temp-orders/' + o.id + '/review', { method: 'POST', body: { action: action, note: note } })
      .then(function () {
        closeModal('reviewModal');
        toast(action === 'approve' ? '审核通过，已转库管员扣库' : '已驳回，退回结算员修改');
        loadOrders();
      }).catch(function (e) { toast(e.message); });
  }

  // ---------- 待扣库单据：追加酒水（经手人独立签字） ----------
  function openAppend(order) {
    ensureAllItems().then(function () {
      orderState.appendOrder = order;
      orderState.appendRows = [];
      $('ap_note').value = '';
      $('appendInfo').innerHTML = '<div class="si-room">' + esc(order.room_name) + ' · ' + esc(order.bill_date) + '</div>' +
        '<div class="si-sign">结算单号：' + esc(order.settle_no || '—') + ' · 原出库合计 ' + fmtNum(order.total_out) +
        ' · 当前状态 ' + (STATUS_TEXT[order.status] || order.status) + '</div>';
      $('ap_addRow').click();
      openModal('appendModal');
      // 立即初始化：确保用户一打开就能签；如动画期间量到 0 宽度，setup 内部会重试
      setupAppendSignPad();
    }).catch(function (e) { toast(e.message); });
  }

  function renderAppendRows() {
    var box = $('apItems');
    if (!orderState.appendRows.length) {
      box.innerHTML = '<div class="oe-empty">还没有追加明细，点"添加一项"选择酒水</div>';
    } else {
      box.innerHTML = orderState.appendRows.map(function (r, idx) {
        return '<div class="oe-row" data-idx="' + idx + '">' +
          '<div><label>分类</label><select class="ap-cat">' + categoryOptions(r.category) + '</select></div>' +
          '<div><label>酒水</label><select class="ap-item">' + itemOptions(r.category, r.item_id) + '</select></div>' +
          '<div><label>追加数量</label><input class="ap-qty" type="number" step="1" min="1" inputmode="numeric" value="' + r.out_qty + '"></div>' +
          '<button class="ap-del oe-del" title="移除">✕</button>' +
        '</div>';
      }).join('');
      Array.prototype.forEach.call(box.querySelectorAll('.oe-row'), function (row) {
        var idx = parseInt(row.getAttribute('data-idx'), 10);
        var catSel = row.querySelector('.ap-cat');
        var itemSel = row.querySelector('.ap-item');
        var qtyInput = row.querySelector('.ap-qty');
        catSel.addEventListener('change', function () {
          orderState.appendRows[idx].category = catSel.value;
          itemSel.innerHTML = itemOptions(catSel.value, null);
          orderState.appendRows[idx].item_id = parseInt(itemSel.value, 10) || null;
          var it = orderState.allItems.find(function (x) { return x.id === orderState.appendRows[idx].item_id; });
          if (it) orderState.appendRows[idx].unit = it.unit;
          updateApTotal();
        });
        itemSel.addEventListener('change', function () {
          orderState.appendRows[idx].item_id = parseInt(itemSel.value, 10) || null;
          var it = orderState.allItems.find(function (x) { return x.id === orderState.appendRows[idx].item_id; });
          if (it) orderState.appendRows[idx].unit = it.unit;
        });
        qtyInput.addEventListener('input', function () {
          orderState.appendRows[idx].out_qty = qtyInput.value;
          updateApTotal();
        });
        row.querySelector('.ap-del').addEventListener('click', function () {
          orderState.appendRows.splice(idx, 1);
          renderAppendRows();
        });
      });
    }
    updateApTotal();
  }

  function updateApTotal() {
    var total = 0;
    orderState.appendRows.forEach(function (r) { total += parseFloat(r.out_qty) || 0; });
    $('apTotal').textContent = '共 ' + orderState.appendRows.length + ' 项 · 追加合计 ' + fmtNum(total);
  }

  function setupAppendSignPad() {
    var cv = $('ap_signCanvas');
    if (!cv) return;
    var rect = cv.getBoundingClientRect();
    var width = rect.width || 300;
    var height = rect.height || 140;
    if (width < 10) {
      // 弹窗已关闭则不再重试，避免定时器空转
      if ($('appendModal').classList.contains('show')) {
        setTimeout(function () { setupAppendSignPad(); }, 120);
      }
      return;
    }
    var dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(width * dpr);
    cv.height = Math.round(height * dpr);
    var ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.lineWidth = 2.4;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.strokeStyle = '#1f2937';
    appendSign.ctx = ctx;
    appendSign.drawing = false;
    appendSign.hasInk = false;
    $('ap_signHint').style.display = 'block';
    if (appendSign.bound) return;
    appendSign.bound = true;
    function start(x, y) {
      if (cv.style.display === 'none' || !appendSign.ctx) return;
      var r = cv.getBoundingClientRect();
      appendSign.ctx.beginPath();
      appendSign.ctx.moveTo(x - r.left, y - r.top);
      appendSign.ctx.lineTo(x - r.left + 0.1, y - r.top + 0.1);
      appendSign.ctx.stroke();
      appendSign.drawing = true;
      if (!appendSign.hasInk) { appendSign.hasInk = true; $('ap_signHint').style.display = 'none'; }
    }
    function move(x, y) {
      if (!appendSign.drawing || !appendSign.ctx) return;
      var r = cv.getBoundingClientRect();
      appendSign.ctx.lineTo(x - r.left, y - r.top);
      appendSign.ctx.stroke();
    }
    function stop() { appendSign.drawing = false; }
    if (window.PointerEvent) {
      cv.addEventListener('pointerdown', function (e) {
        e.preventDefault();
        try { cv.setPointerCapture(e.pointerId); } catch (err) { /* 忽略 */ }
        start(e.clientX, e.clientY);
      });
      cv.addEventListener('pointermove', function (e) { if (appendSign.drawing) { e.preventDefault(); move(e.clientX, e.clientY); } });
      cv.addEventListener('pointerup', stop);
      cv.addEventListener('pointercancel', stop);
    } else {
      cv.addEventListener('touchstart', function (e) { e.preventDefault(); start(e.touches[0].clientX, e.touches[0].clientY); }, { passive: false });
      cv.addEventListener('touchmove', function (e) { e.preventDefault(); move(e.touches[0].clientX, e.touches[0].clientY); }, { passive: false });
      cv.addEventListener('touchend', stop);
      cv.addEventListener('mousedown', function (e) { start(e.clientX, e.clientY); });
      cv.addEventListener('mousemove', function (e) { if (appendSign.drawing) move(e.clientX, e.clientY); });
      cv.addEventListener('mouseup', stop);
    }
  }

  function submitAppend() {
    var o = orderState.appendOrder;
    if (!o) return;
    if (!appendSign.hasInk) { toast('请由追加经手人手写签名'); return; }
    var items = [];
    for (var i = 0; i < orderState.appendRows.length; i++) {
      var r = orderState.appendRows[i];
      var qty = Number(r.out_qty);
      if (!r.item_id) { toast('第 ' + (i + 1) + ' 项未选择酒水'); return; }
      if (!isFinite(qty) || Math.floor(qty) !== qty || qty <= 0) { toast('第 ' + (i + 1) + ' 项追加数量须为正整数'); return; }
      items.push({ item_id: r.item_id, out_qty: qty });
    }
    if (!items.length) { toast('请至少添加一项追加酒水'); return; }
    var payload = {
      items: items,
      signature: $('ap_signCanvas').toDataURL('image/png'),
      note: $('ap_note').value.trim()
    };
    api('/api/temp-orders/' + o.id + '/append', { method: 'POST', body: payload })
      .then(function () {
        closeModal('appendModal');
        toast('追加成功，已累加到出库明细');
        loadOrders(); loadItems();
      }).catch(function (e) { toast(e.message); });
  }

  function openDeduct(order) {
    orderState.deductOrder = order;
    $('deductBody').innerHTML = settlementBodyHtml(order,
      '管理员已审核通过。请依据本正式出库单核对实物与照片，确认后按实用量扣减库存并生成出库流水（完成后单据锁定）：') +
      '<div class="form-row" style="margin-top:14px"><label>扣库备注（可选）</label>' +
      '<textarea id="dd_note" class="field-input" rows="2" placeholder="如 实物核对无误"></textarea></div>';
    openModal('deductModal');
  }

  function submitDeduct() {
    var o = orderState.deductOrder;
    if (!o) return;
    var note = ($('dd_note').value || '').trim();
    if (!confirm('确认扣库？系统将按实用量扣减库存并生成出库流水，完成后单据锁定不可修改。')) return;
    api('/api/temp-orders/' + o.id + '/deduct', { method: 'POST', body: { note: note } }).then(function () {
      closeModal('deductModal');
      toast('扣库完成，库存已按实用量扣减');
      loadOrders();
      loadItems();
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------- 餐饮结算单 日 / 周 / 月 汇总（结算员 / 管理员） ---------- */
  var reportState = { period: 'day', anchor: '' };

  function syncReportUI() {
    Array.prototype.forEach.call($('reportPeriodBar').querySelectorAll('[data-period]'), function (b) {
      b.classList.toggle('active', b.getAttribute('data-period') === reportState.period);
    });
  }

  function openReport() {
    if (!CAN_SETTLE) return;
    if (!$('reportDate').value) $('reportDate').value = reportState.anchor || todayStr();
    reportState.anchor = $('reportDate').value || todayStr();
    syncReportUI();
    loadReport();
    openModal('reportModal');
  }

  function loadReport() {
    var box = $('reportBody');
    var q = 'period=' + encodeURIComponent(reportState.period) + '&date=' + encodeURIComponent(reportState.anchor);
    $('reportExport').href = '/api/reports/settlements/export?' + q;
    box.innerHTML = '<div class="loading">加载中…</div>';
    api('/api/reports/settlements?' + q).then(function (res) {
      renderReport(res.report);
    }).catch(function (e) { box.innerHTML = '<div class="empty-state"><p>' + esc(e.message) + '</p></div>'; });
  }

  function reportTable(title, cols, rows) {
    if (!rows.length) return '';
    return '<div class="report-sec"><h3>' + title + '</h3>' +
      '<table class="detail-table report-table"><thead><tr>' +
      cols.map(function (c) { return '<th>' + c + '</th>'; }).join('') +
      '</tr></thead><tbody>' +
      rows.map(function (r) {
        return '<tr>' + r.map(function (c, i) { return '<td' + (i === 0 ? ' class="name"' : '') + '>' + c + '</td>'; }).join('') + '</tr>';
      }).join('') +
      '</tbody></table></div>';
  }

  function renderReport(r) {
    var box = $('reportBody');
    var s = r.summary || {};
    var periodName = { day: '日汇总', week: '周汇总', month: '月汇总' }[r.period] || '';
    var html = '<div class="report-cards">' +
      '<div class="report-card"><b>' + (s.completed_count || 0) + '</b><span>已完成单</span></div>' +
      '<div class="report-card"><b>¥' + fmtMoney(s.wine_fee) + '</b><span>酒水费用</span></div>' +
      '<div class="report-card"><b>¥' + fmtMoney(s.meal_fee) + '</b><span>餐费</span></div>' +
      '<div class="report-card"><b>¥' + fmtMoney(s.other_fee) + '</b><span>其他费用</span></div>' +
      '<div class="report-card total"><b>¥' + fmtMoney(s.total_fee) + '</b><span>总费用</span></div>' +
      '</div>' +
      '<div class="report-sub"><b class="rep-label">' + esc(periodName) + ' · ' + esc(r.label || '') + '</b><br>待结算 ' +
      (s.open_count || 0) + ' · 待审核 ' + (s.pending_count || 0) + ' · 待扣库 ' + (s.approved_count || 0) +
      ' · 已驳回 ' + (s.rejected_count || 0) +
      (s.headcount ? ' · 用餐人数 ' + s.headcount : '') + '</div>';
    if (!(r.orders || []).length) {
      html += '<div class="empty-state"><p>该时段暂无已完成结算单</p></div>';
      box.innerHTML = html;
      return;
    }
    html += reportTable('按厅房', ['厅房', '单数', '实用量', '总费用(¥)'],
      (r.by_room || []).map(function (x) { return [esc(x.key), x.order_count, fmtNum(x.total_used), fmtMoney(x.total_fee)]; }));
    html += reportTable('按用餐单位', ['用餐单位', '单数', '总费用(¥)'],
      (r.by_meal_unit || []).map(function (x) { return [esc(x.key), x.order_count, fmtMoney(x.total_fee)]; }));
    html += reportTable('按结算类型', ['结算类型', '单数', '总费用(¥)'],
      (r.by_billing_type || []).map(function (x) { return [esc(x.key), x.order_count, fmtMoney(x.total_fee)]; }));
    html += reportTable('酒水使用汇总', ['酒水', '分类', '实用量', '金额(¥)'],
      (r.by_item || []).map(function (x) { return [esc(x.key), esc(x.category || '—'), fmtNum(x.qty) + (x.unit ? ' ' + esc(x.unit) : ''), fmtMoney(x.amount)]; }));
    if (r.period !== 'day') {
      html += reportTable('每日汇总', ['日期', '单数', '实用量', '总费用(¥)'],
        (r.daily || []).map(function (x) { return [esc(x.key) + ' ' + esc(x.weekday || ''), x.order_count, fmtNum(x.total_used), fmtMoney(x.total_fee)]; }));
    }
    html += reportTable(r.period === 'day' ? '当日已完成单据' : '已完成单据', ['日期', '厅房', '用餐单位', '类型', '总费用(¥)'],
      (r.orders || []).map(function (o) {
        return [esc(o.bill_date) + '<div class="rep-sub">' + esc(o.settle_no || '') + '</div>', esc(o.room_name), esc(o.meal_unit || '—'), esc(o.billing_type || '—'), fmtMoney(o.total_fee)];
      }));
    box.innerHTML = html;
  }

  /* ================= v1.0.1：日加补贴（结算员登记 / 管理员确认审核） ================= */
  var OT_DAY_STATUS = { unsubmitted: '待提交', pending: '待管理员确认', approved: '已确认', rejected: '已驳回' };
  var otState = {
    sub: 'records', month: todayStr().slice(0, 7), keyword: '',
    records: [], summary: {}, days: [], persons: [],
    editBatch: null, editType: '日加补贴', selected: [], editPhotos: [], timer: null,
    dayDate: '', day: null
  };

  function weekdayCN(dateStr) {
    var p = String(dateStr || '').split('-');
    if (p.length !== 3) return '';
    var d = new Date(parseInt(p[0], 10), parseInt(p[1], 10) - 1, parseInt(p[2], 10));
    return ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][d.getDay()] || '';
  }

  /* ---------- 子页签：登记明细 / 统计汇总 ---------- */
  function renderOtSubTab() {
    var rec = otState.sub !== 'stats';
    $('otRecordsTab').style.display = rec ? 'block' : 'none';
    $('otStatsTab').style.display = rec ? 'none' : 'block';
    Array.prototype.forEach.call($('otSubTabs').querySelectorAll('[data-ottab]'), function (b) {
      b.classList.toggle('active', b.getAttribute('data-ottab') === otState.sub);
    });
  }

  /* ---------- 人员名单（结算员提前录入，登记时勾选） ---------- */
  function loadOtPersons() {
    return api('/api/overtime/persons').then(function (res) {
      otState.persons = res.persons || [];
      renderOtRoster();
      if ($('otModal').classList.contains('show')) otRefreshPersonChips();
    }).catch(function () { /* 静默 */ });
  }

  function renderOtRoster() {
    var box = $('otRosterList');
    if (!otState.persons.length) {
      box.innerHTML = '<div class="roster-empty">名单为空。请在下方输入姓名添加（结算员提前录入全部人员，登记时直接勾选）</div>';
      return;
    }
    box.innerHTML = otState.persons.map(function (p) {
      return '<span class="roster-chip">' + esc(p.name) +
        '<button type="button" class="roster-del" data-otp-del="' + p.id + '" title="从名单移除" aria-label="移除">✕</button></span>';
    }).join('');
  }

  function addOtPerson() {
    var name = ($('otRosterInput').value || '').trim();
    if (!name) { toast('请输入姓名'); return; }
    api('/api/overtime/persons', { method: 'POST', body: { name: name } }).then(function () {
      $('otRosterInput').value = '';
      try { $('otRosterInput').focus(); } catch (e) {}
      loadOtPersons();
    }).catch(function (e) { toast(e.message); });
  }

  function deleteOtPerson(pid) {
    if (!confirm('从人员名单移除该人员？（不影响已登记的补贴记录）')) return;
    api('/api/overtime/persons/' + pid, { method: 'DELETE' }).then(function () {
      toast('已从名单移除');
      loadOtPersons();
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------- 登记明细与统计 ---------- */
  function loadOvertime() {
    var m = $('otMonth') && $('otMonth').value;
    if (m) otState.month = m;
    var q = 'month=' + encodeURIComponent(otState.month) + '&keyword=' + encodeURIComponent(otState.keyword || '');
    api('/api/overtime?' + q).then(function (res) {
      otState.records = res.records || [];
      otState.summary = res.summary || {};
      otState.days = res.days || [];
      renderOvertime();
    }).catch(function (e) {
      $('otList').innerHTML = '<div class="empty-state"><p>' + esc(e.message) + '</p></div>';
    });
  }

  function otBatches() {
    var map = {}, list = [];
    otState.records.forEach(function (r) {
      var key = r.batch_no ? 'b:' + r.batch_no : 'l:' + r.id;
      if (!map[key]) {
        map[key] = {
          key: key, batch_no: r.batch_no || '', legacy: !!r.legacy, date: r.work_date,
          type: r.ot_type, start: r.start_time || '', end: r.end_time || '', tier: r.tier || 0,
          amount: r.amount || 0, note: r.note || '', operator: r.operator || '',
          created_at: r.created_at || '', day_status: r.day_status || 'unsubmitted',
          photos: [], names: [], total: 0
        };
        list.push(map[key]);
      }
      var b = map[key];
      b.names.push(r.person_name);
      if (!b.photos.length && r.photos && r.photos.length) b.photos = r.photos.slice();
      b.total = Math.round((b.total + (r.amount || 0)) * 100) / 100;
      if (!b.note && r.note) b.note = r.note;
      if (!b.created_at && r.created_at) b.created_at = r.created_at;
    });
    return list;
  }

  function otTierText(b) {
    if (b.type === '值班') return '值班 · 10元/人·次';
    var tier = parseInt(b.tier || 0, 10);
    return tier + ' 档 · ' + fmtMoney(tier * 10) + '元/人·次';
  }

  function otTimeText(b) {
    if (b.type === '值班') return '值班 · 10元/人·次';
    return (b.start || '—') + '–' + (b.end || '—');
  }

  function renderOtAdminConfirmBar() {
    var bar = $('otAdminConfirmBar');
    if (!bar) return;
    bar.style.display = IS_ADMIN ? 'block' : 'none';
    if (!IS_ADMIN) return;
    var pending = (otState.days || []).filter(function (d) { return d.status === 'pending'; });
    $('otAdminConfirmTip').textContent = pending.length
      ? '待确认：' + pending.map(function (d) { return d.date; }).join('、')
      : '当前暂无待确认的每日汇总';
  }

  function renderOvertime() {
    renderOtAdminConfirmBar();
    var s = otState.summary || {};
    $('otStats').innerHTML =
      '<div class="ot-stat"><span>补贴人次</span><b>' + (s.count || 0) + '</b></div>' +
      '<div class="ot-stat money"><span>补贴合计</span><b>¥' + fmtMoney(s.total_amount || 0) + '</b></div>' +
      '<div class="ot-stat ok"><span>已确认</span><b>¥' + fmtMoney(s.approved_amount || 0) + '</b></div>' +
      '<div class="ot-stat warn"><span>待确认</span><b>¥' + fmtMoney(s.pending_amount || 0) + '</b></div>';
    renderOtDayBox();
    renderOtPersonBox();

    var list = otBatches();
    var box = $('otList');
    if (!list.length) {
      box.innerHTML = '<div class="empty-state"><svg class="empty-icon"><use href="#i-clock"></use></svg>' +
        '<p>本月暂无补贴记录</p><p class="empty-sub">点右上角“新增补贴”，勾选人员即可</p></div>';
      return;
    }
    box.innerHTML = list.map(function (b) {
      var locked = b.day_status === 'approved';
      var names = b.names.map(function (n) {
        return '<span class="ot-pchip">' + esc(n) + '<i>¥' + fmtMoney(b.amount) + '</i></span>';
      }).join('');
      var cls = b.type === '值班' ? 'duty' : (b.tier >= 2 ? 'tier2' : 'tier1');
      return '<div class="order-card ot-card' + (locked ? ' locked' : '') + '" data-ot-batch="' + esc(b.key) + '">' +
        '<div class="order-top"><div>' +
          '<div class="order-room">' + esc(b.type) +
            ' <span class="ot-badge ' + cls + '">' + esc(otTierText(b)) + '</span></div>' +
          '<div class="order-date">' + esc(b.date) + '（' + weekdayCN(b.date) + '）· ' + esc(otTimeText(b)) +
            ' · ' + b.names.length + ' 人</div>' +
        '</div>' +
        '<div class="ot-side"><div class="ot-amount">¥' + fmtMoney(b.total) + '</div>' +
          '<span class="ot-daytag otd-' + esc(b.day_status) + '">' + esc(OT_DAY_STATUS[b.day_status] || '待提交') + '</span></div></div>' +
        '<div class="ot-persons">' + names + '</div>' +
        (b.photos && b.photos.length ? '<div class="photo-grid detail-photos ot-photos">' +
          b.photos.map(function (u) { return prodThumbHtml(u, '补贴现场照片'); }).join('') + '</div>' : '') +
        '<div class="order-meta"><span>登记人 <b>' + esc(b.operator || '—') + '</b></span>' +
          '<span>登记时间 <b>' + esc(b.created_at || '—') + '</b></span></div>' +
        (b.note ? '<div class="order-note">' + esc(b.note) + '</div>' : '') +
        '<div class="ot-actions">' +
          '<button type="button" class="ot-day" data-ot-day="' + esc(b.date) + '">每日汇总表</button>' +
          (b.legacy || locked || !CAN_SETTLE ? '' :
            '<button type="button" class="ot-edit" data-ot-edit="' + esc(b.batch_no) + '">编辑</button>' +
            '<button type="button" class="ot-del" data-ot-del="' + esc(b.batch_no) + '">删除</button>') +
          (b.legacy ? '<span class="ot-legacy-tip">旧版加班记录（只读，可删除后重登）</span>' : '') +
        '</div>' +
        '</div>';
    }).join('');
  }

  function renderOtDayBox() {
    var box = $('otDayBox');
    var days = otState.days || [];
    var html = '<div class="report-sec"><h3>每日汇总表（传给管理员确认审核）</h3>';
    if (!days.length) {
      html += '<div class="ot-empty-line">本月暂无补贴数据</div></div>';
      box.innerHTML = html;
      return;
    }
    html += '<div class="ot-day-list">' + days.map(function (d) {
      return '<div class="ot-day-row" data-ot-day="' + esc(d.date) + '">' +
        '<div class="ot-day-main"><b>' + esc(d.date) + '</b><span>' + weekdayCN(d.date) + ' · ' +
          d.count + ' 人次 · ¥' + fmtMoney(d.total_amount) + '</span></div>' +
        '<span class="ot-daytag otd-' + esc(d.status) + '">' + esc(d.status_text || OT_DAY_STATUS[d.status] || '') + '</span>' +
        '</div>';
    }).join('') + '</div></div>';
    box.innerHTML = html;
  }

  function renderOtPersonBox() {
    var box = $('otPersonBox');
    var s = otState.summary || {};
    var byPerson = s.by_person || [], byType = s.by_type || [];
    if (!byPerson.length) { box.innerHTML = ''; return; }
    var html = '<div class="report-sec"><h3>按人汇总</h3><table class="detail-table report-table"><thead><tr>' +
      '<th>姓名</th><th>人次</th><th>金额(¥)</th></tr></thead><tbody>' +
      byPerson.map(function (p) {
        return '<tr><td class="name">' + esc(p.key) + '</td><td>' + p.count + '</td><td>' + fmtMoney(p.amount) + '</td></tr>';
      }).join('') + '</tbody></table></div>';
    html += '<div class="report-sec"><h3>按类型汇总</h3><table class="detail-table report-table"><thead><tr>' +
      '<th>类型</th><th>人次</th><th>金额(¥)</th></tr></thead><tbody>' +
      byType.map(function (p) {
        return '<tr><td class="name">' + esc(p.key) + '</td><td>' + p.count + '</td><td>' + fmtMoney(p.amount) + '</td></tr>';
      }).join('') + '</tbody></table></div>';
    box.innerHTML = html;
  }

  /* ---------- 登记 / 编辑弹窗 ---------- */
  function otSyncType() {
    Array.prototype.forEach.call($('otTypeChips').querySelectorAll('[data-ottype]'), function (b) {
      b.classList.toggle('active', b.getAttribute('data-ottype') === otState.editType);
    });
    $('otTimeRow').style.display = otState.editType === '值班' ? 'none' : 'block';
  }

  function otRefreshPersonChips() {
    var box = $('otPersonChips');
    if (!otState.persons.length) {
      box.innerHTML = '<span class="ot-empty-hint">名单为空，请先录入全部人员姓名</span>';
    } else {
      box.innerHTML = otState.persons.map(function (p) {
        var on = otState.selected.indexOf(p.name) >= 0;
        return '<button type="button" class="sel-chip ot-pick' + (on ? ' active' : '') + '" data-otname="' +
          esc(p.name) + '">' + esc(p.name) + '</button>';
      }).join('');
    }
    $('otPersonHint').innerHTML = '已选 <b>' + otState.selected.length + '</b> 人' +
      (otState.persons.length ? ' / 名单 ' + otState.persons.length + ' 人' : '') +
      ' · <button type="button" class="link-btn" id="otGoRoster">' +
      (otState.persons.length ? '管理人员名单' : '去录入人员名单') + '</button>';
  }

  function otParseHM(v) {
    var m = /^(\d{1,2}):(\d{2})$/.exec(String(v || '').trim());
    if (!m) return null;
    var h = parseInt(m[1], 10), mi = parseInt(m[2], 10);
    if (h > 23 || mi > 59) return null;
    return h * 60 + mi;
  }

  function otCalcPreview() {
    var type = otState.editType;
    var n = otState.selected.length;
    var per = 0, rule = '';
    if (type === '值班') {
      per = 10; rule = '值班：10 元/人·次';
    } else {
      var s = otParseHM($('ot_start').value), e = otParseHM($('ot_end').value);
      if (s === null || e === null) {
        rule = '请填写对客服务起止时间（上午6:55前¥20、8:55前¥10；下午21:05后¥10、22:35后¥20；中午13:35-15:55有交集另加¥10，各项可叠加）';
      } else {
        var parts = [], tier = 0;
        if (s <= 6 * 60 + 55) { tier += 2; parts.push('上午6:55前 ¥20'); }
        else if (s <= 8 * 60 + 55) { tier += 1; parts.push('上午8:55前 ¥10'); }
        if (e >= 22 * 60 + 35) { tier += 2; parts.push('下午22:35后 ¥20'); }
        else if (e >= 21 * 60 + 5) { tier += 1; parts.push('下午21:05后 ¥10'); }
        if (s <= e && s <= 15 * 60 + 55 && e >= 13 * 60 + 35) { tier += 1; parts.push('中午时段 ¥10'); }
        if (!tier) {
          rule = '该起止时间未达到补贴时段（上午8:55前 / 下午21:05后 / 中午13:35-15:55）';
        } else {
          per = tier * 10;
          rule = parts.join(' + ') + ' = ' + per + ' 元/人·次';
        }
      }
    }
    $('otPreviewRule').textContent = rule + ' × ' + n + ' 人';
    $('otPreview').textContent = '¥' + fmtMoney(per * n);
  }

  function openOtEdit(batchNo) {
    otState.editBatch = batchNo || null;
    var recs = batchNo ? otState.records.filter(function (r) { return r.batch_no === batchNo; }) : [];
    var first = recs[0] || null;
    $('otModalTitle').textContent = first ? '编辑日加补贴' : '新增日加补贴';
    $('ot_date').value = first ? first.work_date : todayStr();
    otState.editType = first ? first.ot_type : '日加补贴';
    if (first) {
      $('ot_start').value = first.start_time || '';
      $('ot_end').value = first.end_time || '';
    } else {
      var ls = '', le = '';
      try { ls = localStorage.getItem('ot_last_start') || ''; le = localStorage.getItem('ot_last_end') || ''; } catch (e) {}
      $('ot_start').value = ls;
      $('ot_end').value = le;
    }
    $('ot_note').value = first ? (first.note || '') : '';
    otState.editPhotos = first ? ((first.photos || []).slice()) : [];
    renderPhotos('otPhotos', otState.editPhotos);
    otState.selected = recs.map(function (r) { return r.person_name; });
    otSyncType();
    otRefreshPersonChips();
    otCalcPreview();
    loadOtPersons();
    openModal('otModal');
  }

  function saveOt() {
    var wd = $('ot_date').value;
    if (!wd) { toast('请选择补贴日期'); return; }
    var type = otState.editType;
    var payload = { work_date: wd, type: type, note: ($('ot_note').value || '').trim(),
                    persons: otState.selected.slice(), photos: otState.editPhotos.slice() };
    if (type === '日加补贴') {
      payload.start_time = $('ot_start').value;
      payload.end_time = $('ot_end').value;
      if (!payload.start_time || !payload.end_time) { toast('请填写对客服务起止时间'); return; }
    }
    if (!payload.persons.length) { toast('请勾选补贴人员'); return; }
    var batch = otState.editBatch;
    var req = batch
      ? api('/api/overtime/batch/' + encodeURIComponent(batch), { method: 'PUT', body: payload })
      : api('/api/overtime', { method: 'POST', body: payload });
    req.then(function (res) {
      if (type === '日加补贴') {
        try {
          localStorage.setItem('ot_last_start', payload.start_time);
          localStorage.setItem('ot_last_end', payload.end_time);
        } catch (e) {}
      }
      closeModal('otModal');
      // 确认保存后自动把当日汇总提交管理员审核
      return api('/api/overtime/day-review', { method: 'POST', body: { date: wd } })
        .then(function () {
          toast((batch ? '已保存' : '已登记') + ' ' + payload.persons.length + ' 人，每人 ¥' +
            fmtMoney(res.amount_per_person) + '；已自动提交管理员确认');
        })
        .catch(function (e) {
          toast((batch ? '已保存' : '已登记') + ' 成功；自动提交未成功：' + e.message);
        });
    }).then(function () {
      loadOvertime();
    }).catch(function (e) { toast(e.message); });
  }

  function deleteOtBatch(batchNo) {
    if (!batchNo) return;
    if (!confirm('确定删除该批补贴记录？同批次勾选的人员记录将一并删除。')) return;
    api('/api/overtime/batch/' + encodeURIComponent(batchNo), { method: 'DELETE' }).then(function () {
      toast('已删除');
      loadOvertime();
    }).catch(function (e) { toast(e.message); });
  }

  /* ---------- 每日汇总表（结算员提交 → 管理员确认审核） ---------- */
  function openOtDay(date) {
    otState.dayDate = date;
    otState.day = null;
    $('otDayTitle').textContent = '每日补贴汇总表 · ' + date;
    $('otDayBody').innerHTML = '<div class="loading">加载中…</div>';
    $('otDayFoot').innerHTML = '';
    openModal('otDayModal');
    loadOtDay();
  }

  function loadOtDay() {
    api('/api/overtime/day-summary?date=' + encodeURIComponent(otState.dayDate)).then(function (res) {
      otState.day = res.summary || null;
      renderOtDay();
    }).catch(function (e) {
      $('otDayBody').innerHTML = '<div class="empty-state"><p>' + esc(e.message) + '</p></div>';
    });
  }

  function renderOtDay() {
    var s = otState.day;
    if (!s) return;
    var rv = s.review || {};
    var st = rv.status || 'unsubmitted';
    var html = '<div class="ot-day-head">' +
      '<div class="ot-day-num"><span>补贴日期</span><b>' + esc(s.date) + '（' + weekdayCN(s.date) + '）</b></div>' +
      '<div class="ot-day-num"><span>补贴人次</span><b>' + s.count + '</b></div>' +
      '<div class="ot-day-num money"><span>补贴合计</span><b>¥' + fmtMoney(s.total_amount) + '</b></div>' +
      '<div class="ot-day-num"><span>汇总状态</span><b><span class="ot-daytag otd-' + esc(st) + '">' +
        esc(rv.status_text || OT_DAY_STATUS[st] || '') + '</span></b></div>' +
      '</div>';
    var flow = [];
    if (rv.submitted_by) flow.push('提交：' + esc(rv.submitted_by) + ' ' + esc(rv.submitted_at || ''));
    if (rv.reviewed_by) flow.push('确认：' + esc(rv.reviewed_by) + ' ' + esc(rv.reviewed_at || ''));
    if (rv.note) flow.push('审核意见：' + esc(rv.note));
    if (flow.length) html += '<div class="ot-day-flow">' + flow.join(' · ') + '</div>';
    html += '<div class="report-sec"><h3>按人汇总</h3><table class="detail-table report-table"><thead><tr>' +
      '<th>姓名</th><th>人次</th><th>金额(¥)</th></tr></thead><tbody>' +
      (s.by_person || []).map(function (p) {
        return '<tr><td class="name">' + esc(p.name) + '</td><td>' + p.count + '</td><td>' + fmtMoney(p.amount) + '</td></tr>';
      }).join('') +
      '<tr class="ot-total-row"><td class="name">合计</td><td>' + s.count + '</td><td>' + fmtMoney(s.total_amount) + '</td></tr>' +
      '</tbody></table></div>';
    html += '<div class="report-sec"><h3>登记明细</h3><table class="detail-table report-table"><thead><tr>' +
      '<th>姓名</th><th>类型</th><th>起止时间</th><th>档位</th><th>金额(¥)</th><th>备注</th></tr></thead><tbody>' +
      (s.records || []).map(function (r) {
        var tierTxt = r.ot_type === '值班' ? '值班' : ((r.tier || 0) + '档 +' + fmtMoney((r.tier || 0) * 10));
        var timeTxt = r.ot_type === '值班' ? '—' : esc((r.start_time || '—') + '–' + (r.end_time || '—'));
        return '<tr><td class="name">' + esc(r.person_name) + '</td><td>' + esc(r.ot_type) + '</td><td>' + timeTxt +
          '</td><td>' + tierTxt + '</td><td>' + fmtMoney(r.amount) + '</td><td>' + esc(r.note || '') + '</td></tr>';
      }).join('') + '</tbody></table></div>';
    if (st === 'rejected' && rv.note) {
      html += '<div class="ot-day-reject">管理员驳回原因：' + esc(rv.note) + '（可修改当日记录后重新提交）</div>';
    }
    if (CAN_REVIEW && st === 'pending') {
      html += '<div class="form-row" style="margin-top:10px"><label>审核意见（驳回时必填）</label>' +
        '<textarea id="otDayNote" class="field-input" rows="2" placeholder="如 核对无误 / 驳回原因"></textarea></div>';
    }
    $('otDayBody').innerHTML = html;

    var foot = '<a class="btn btn-ghost" href="/api/overtime/day-summary/export?date=' +
      encodeURIComponent(s.date) + '" download>导出汇总表</a>';
    if (CAN_SETTLE && (st === 'unsubmitted' || st === 'rejected')) {
      foot += '<button class="btn btn-primary" id="otDaySubmit">' +
        (st === 'rejected' ? '重新提交' : '提交确认') + '</button>';
    }
    if (CAN_REVIEW && st === 'pending') {
      foot += '<button class="btn btn-ghost" id="otDayReject">驳回</button>' +
        '<button class="btn btn-primary btn-lg" id="otDayApprove">确认通过</button>';
    }
    if (CAN_REVIEW && st === 'approved') {
      foot += '<button class="btn btn-ghost" id="otDayReopen">撤销确认</button>';
    }
    foot += '<button class="btn btn-ghost" data-close="otDayModal">关闭</button>';
    $('otDayFoot').innerHTML = foot;

    var sb = $('otDaySubmit');
    if (sb) sb.addEventListener('click', function () { submitOtDay(s.date); });
    var rj = $('otDayReject');
    if (rj) rj.addEventListener('click', function () { reviewOtDay('reject'); });
    var ap = $('otDayApprove');
    if (ap) ap.addEventListener('click', function () { reviewOtDay('approve'); });
    var ro = $('otDayReopen');
    if (ro) ro.addEventListener('click', function () { reopenOtDay(); });
  }

  function submitOtDay(date) {
    if (!confirm('将 ' + date + ' 的补贴汇总表提交管理员确认审核？提交后当天记录暂不可修改，待管理员确认。')) return;
    api('/api/overtime/day-review', { method: 'POST', body: { date: date } }).then(function () {
      toast('已提交管理员确认');
      loadOtDay();
      loadOvertime();
    }).catch(function (e) { toast(e.message); });
  }

  function reviewOtDay(action) {
    var s = otState.day;
    if (!s) return;
    var noteEl = $('otDayNote');
    var note = noteEl ? noteEl.value.trim() : '';
    if (action === 'reject' && !note) { toast('请填写驳回原因'); return; }
    if (!confirm(action === 'approve'
      ? '确认通过该日补贴汇总表？确认后当天记录锁定，不可再修改。'
      : '确认驳回该日补贴汇总表？将退回结算员修改。')) return;
    api('/api/overtime/day-review/' + encodeURIComponent(s.date) + '/' + action, { method: 'POST', body: { note: note } })
      .then(function () {
        toast(action === 'approve' ? '已确认通过' : '已驳回');
        if (action === 'approve') {
          closeModal('otDayModal');   // 确认通过后自动关闭页面
        } else {
          loadOtDay();
        }
        loadOvertime();
      }).catch(function (e) { toast(e.message); });
  }

  function reopenOtDay() {
    var s = otState.day;
    if (!s) return;
    if (!confirm('确认撤销 ' + s.date + ' 的汇总确认？撤销后当日记录可重新修改、提交并再次审核。')) return;
    api('/api/overtime/day-review/' + encodeURIComponent(s.date) + '/reopen', { method: 'POST', body: {} })
      .then(function () {
        toast('已撤销确认');
        loadOtDay();
        loadOvertime();
      }).catch(function (e) { toast(e.message); });
  }

  /* ================= v5：库存盘点（酒水 / 餐具） ================= */
  var stockState = { kind: 'liquor', scope: 'all', category: '', list: [], current: null };

  function stStatusText(s) { return s === 'done' ? '已完成' : '进行中'; }

  function syncStKindBar() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-stkind]'), function (b) {
      b.classList.toggle('active', b.getAttribute('data-stkind') === stockState.kind);
    });
    $('stTitle').textContent = stockState.kind === 'tableware' ? '餐具盘点' : '库存盘点';
    var bar = $('stKindBar');
    bar.style.display = IS_ADMIN ? 'flex' : 'none';
  }

  function loadStocktakes() {
    var box = $('stList');
    if (!stockState.list.length) box.innerHTML = '<div class="loading">加载中…</div>';
    api('/api/stocktakes?kind=' + stockState.kind).then(function (res) {
      stockState.list = res.stocktakes || [];
      renderStocktakes();
    }).catch(function (e) {
      box.innerHTML = '<div class="empty-state"><p>' + esc(e.message) + '</p></div>';
    });
  }

  function renderStocktakes() {
    var box = $('stList');
    if (!stockState.list.length) {
      box.innerHTML = '<div class="empty-state"><svg class="empty-icon"><use href="#i-clipboard"></use></svg>' +
        '<p>暂无盘点单</p><p class="empty-sub">点上方“新建盘点”开始全量或按分类盘点</p></div>';
      return;
    }
    box.innerHTML = stockState.list.map(function (st) {
      var done = st.status === 'done';
      var valTxt = st.kind === 'liquor'
        ? ' / ¥' + fmtMoney(st.profit_value) + ' · ¥' + fmtMoney(st.loss_value) : '';
      return '<div class="order-card st-card' + (done ? ' done' : '') + '" data-st-id="' + st.id + '">' +
        '<div class="order-top"><div class="order-room">盘点单 #' + st.id +
          ' <span class="order-status ' + (done ? 'settled' : 'open') + '">' + stStatusText(st.status) + '</span></div>' +
          '<div class="order-count">' + st.counted_count + ' / ' + st.item_count + ' 项</div></div>' +
        '<div class="order-meta">' + (st.scope === 'all' ? '全量盘点' : '分类：' + esc(st.category)) +
          ' · ' + esc(st.operator) + ' · ' + esc(st.created_at) + '</div>' +
        (done ? '<div class="order-chips"><span class="oc-chip profit">盘盈 +' + fmtNum(st.profit_qty) +
          (st.kind === 'liquor' ? ' / ¥' + fmtMoney(st.profit_value) : '') + '</span>' +
          '<span class="oc-chip loss">盘亏 -' + fmtNum(st.loss_qty) +
          (st.kind === 'liquor' ? ' / ¥' + fmtMoney(st.loss_value) : '') + '</span></div>' : '') +
        (st.note ? '<div class="order-note">' + esc(st.note) + '</div>' : '') +
        '</div>';
    }).join('');
    Array.prototype.forEach.call(box.querySelectorAll('[data-st-id]'), function (c) {
      c.addEventListener('click', function () { openStocktake(parseInt(c.getAttribute('data-st-id'), 10)); });
    });
  }

  function openStCreate() {
    if (stockState.kind === 'tableware' && !tablewareState.items.length) {
      api('/api/tableware').then(function (res) {
        tablewareState.items = res.items || [];
        buildStCreate();
      }).catch(function (e) { toast(e.message); });
      return;
    }
    buildStCreate();
  }

  function buildStCreate() {
    stockState.scope = 'all';
    stockState.category = '';
    $('stNote').value = '';
    $('stCatRow').style.display = 'none';
    Array.prototype.forEach.call(document.querySelectorAll('#stScopeChips .sel-chip'), function (b) {
      b.classList.toggle('active', b.getAttribute('data-scope') === 'all');
    });
    var cats = [];
    if (stockState.kind === 'tableware') {
      (tablewareState.items || []).forEach(function (i) { if (i.category && cats.indexOf(i.category) < 0) cats.push(i.category); });
    } else {
      cats = CATEGORIES.slice();
      state.items.forEach(function (i) { if (i.category && cats.indexOf(i.category) < 0) cats.push(i.category); });
    }
    cats = cats.filter(function (c, i, a) { return c && a.indexOf(c) === i; });
    $('stCatSelect').innerHTML = cats.map(function (c) {
      return '<option value="' + esc(c) + '">' + esc(c) + '</option>';
    }).join('');
    $('stCreateTitle').textContent = stockState.kind === 'tableware' ? '新建餐具盘点' : '新建库存盘点';
    openModal('stCreateModal');
  }

  function submitStCreate() {
    var payload = {
      kind: stockState.kind,
      scope: stockState.scope,
      category: stockState.scope === 'category' ? $('stCatSelect').value : '',
      note: $('stNote').value.trim()
    };
    if (payload.scope === 'category' && !payload.category) { toast('请选择盘点分类'); return; }
    api('/api/stocktakes', { method: 'POST', body: payload }).then(function (res) {
      closeModal('stCreateModal');
      stockState.list = [];
      loadStocktakes();
      openStocktakeDetail(res.stocktake);
    }).catch(function (e) { toast(e.message); });
  }

  function openStocktake(id) {
    api('/api/stocktakes/' + id).then(function (res) { openStocktakeDetail(res.stocktake); })
      .catch(function (e) { toast(e.message); });
  }

  function stRoomsSum(row) {
    var sum = 0, any = false, bad = false;
    Array.prototype.forEach.call(row.querySelectorAll('.st-room-in'), function (inp) {
      var raw = (inp.value || '').trim();
      if (raw === '') return;
      if (!/^\d+$/.test(raw)) { bad = true; return; }
      any = true; sum += parseInt(raw, 10);
    });
    return { sum: sum, any: any, bad: bad };
  }

  function paintTwRow(row) {
    var book = parseFloat(row.getAttribute('data-book')) || 0;
    var r = stRoomsSum(row);
    var actEl = row.querySelector('.st-tw-actual');
    var dEl = row.querySelector('.st-diff');
    dEl.className = 'st-diff';
    if (r.bad) { actEl.textContent = '格式有误'; dEl.textContent = '—'; return; }
    if (!r.any) { actEl.textContent = '未盘'; dEl.textContent = '—'; return; }
    actEl.textContent = fmtNum(r.sum);
    var diff = r.sum - book;
    dEl.textContent = diff > 0 ? '+' + fmtNum(diff) : fmtNum(diff);
    if (diff > 0) dEl.classList.add('profit');
    if (diff < 0) dEl.classList.add('loss');
  }

  function paintLiquorRow(row) {
    var inp = row.querySelector('.st-actual');
    var dEl = row.querySelector('.st-diff');
    dEl.className = 'st-diff';
    var raw = inp ? (inp.value || '').trim() : '';
    if (raw === '' || !/^\d+$/.test(raw)) { dEl.textContent = '—'; return; }
    var book = parseFloat(row.getAttribute('data-book')) || 0;
    var diff = parseInt(raw, 10) - book;
    dEl.textContent = diff > 0 ? '+' + fmtNum(diff) : fmtNum(diff);
    if (diff > 0) dEl.classList.add('profit');
    if (diff < 0) dEl.classList.add('loss');
  }

  function updateStLive() {
    var el = $('stLiveSum');
    if (!el) return;
    var st = stockState.current;
    var isTw = st && st.kind === 'tableware';
    var rows = $('stDetailBody') ? $('stDetailBody').querySelectorAll('.st-row') : [];
    var counted = 0, p = 0, l = 0;
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      var book = parseFloat(row.getAttribute('data-book')) || 0;
      var sum = null;
      if (isTw) {
        var r = stRoomsSum(row);
        if (r.any && !r.bad) sum = r.sum;
      } else {
        var inp = row.querySelector('.st-actual');
        var raw = inp ? (inp.value || '').trim() : '';
        if (raw !== '' && /^\d+$/.test(raw)) sum = parseInt(raw, 10);
      }
      if (sum === null) continue;
      counted++;
      var d = sum - book;
      if (d > 0) p += d; else if (d < 0) l -= d;
    }
    el.innerHTML = '<span>已盘 <b>' + counted + '</b> / ' + rows.length + ' 项</span>' +
      '<span>盘盈 <b class="profit">+' + fmtNum(p) + '</b></span>' +
      '<span>盘亏 <b class="loss">-' + fmtNum(l) + '</b></span>';
  }

  function openStocktakeDetail(st) {
    stockState.current = st;
    var done = st.status === 'done';
    var money = st.kind === 'liquor';
    var isTw = st.kind === 'tableware';
    var rooms = st.rooms || [];
    $('stDetailTitle').textContent = (isTw ? '餐具盘点' : '库存盘点') + ' #' + st.id;
    var html = '<div class="st-info">' +
      '<div class="st-info-row"><span>' + (st.scope === 'all' ? '全量盘点' : '分类：' + esc(st.category)) + '</span>' +
        '<span class="order-status ' + (done ? 'settled' : 'open') + '">' + stStatusText(st.status) + '</span></div>' +
      '<div class="st-info-sub">盘点人：' + esc(st.operator) + ' · 创建 ' + esc(st.created_at) +
        (st.finished_at ? ' · 完成 ' + esc(st.finished_at) : '') + '</div>' +
      '</div>';
    if (isTw) {
      html += '<div class="st-tw-tip">按厅房分别录入实盘数，系统自动汇总合计并与账面数比对盈亏；某厅房留空视为该处无存放。</div>';
    } else {
      html += '<div class="st-head"><span>名称 / 账面数</span><span>实盘数</span><span>盈亏</span></div>';
    }
    html += '<div class="st-rows">';
    st.items.forEach(function (it) {
      var diffCls = it.diff > 0 ? ' profit' : (it.diff < 0 ? ' loss' : '');
      var diffTxt = it.diff > 0 ? '+' + fmtNum(it.diff) : (it.diff < 0 ? fmtNum(it.diff) : (it.counted ? '0' : '—'));
      if (!isTw) {
        html += '<div class="st-row" data-sid="' + it.id + '" data-book="' + it.book_qty + '">' +
          '<div class="st-item">' + prodThumbHtml(it.photo, it.item_name) +
            '<div class="st-main"><div class="st-name">' + esc(it.item_name) + '</div>' +
            '<div class="st-sub">账面 ' + fmtNum(it.book_qty) + ' ' + esc(it.unit) +
            (it.spec ? ' · ' + esc(it.spec) : '') + (money && it.price ? ' · 进 ¥' + fmtNum(it.price) : '') + '</div></div></div>' +
          (done
            ? '<div class="st-actual-ro">' + fmtNum(it.actual_qty) + (it.counted ? '' : '<span class="st-un">未盘</span>') + '</div>'
            : '<input class="st-actual field-input" type="number" step="1" min="0" inputmode="numeric" value="' +
              (it.counted ? it.actual_qty : '') + '" placeholder="' + fmtNum(it.book_qty) + '">') +
          '<div class="st-diff' + diffCls + '">' + diffTxt + '</div>' +
          '</div>';
        return;
      }
      var rc = it.room_counts || {};
      var itemHead = '<div class="st-item">' + prodThumbHtml(it.photo, it.item_name) +
        '<div class="st-main"><div class="st-name">' + esc(it.item_name) + '</div>' +
        '<div class="st-sub">账面 ' + fmtNum(it.book_qty) + ' ' + esc(it.unit) +
        (it.spec ? ' · ' + esc(it.spec) : '') + '</div></div></div>';
      if (done) {
        var tags = rooms.filter(function (rm) {
          return rc[rm] !== undefined && rc[rm] !== null && rc[rm] !== '';
        }).map(function (rm) {
          return '<span class="st-rc-tag">' + esc(rm) + ' <b>' + fmtNum(rc[rm]) + '</b></span>';
        }).join('');
        html += '<div class="st-row st-row-tw" data-sid="' + it.id + '" data-book="' + it.book_qty + '">' +
          '<div class="st-tw-top">' + itemHead +
            '<div class="st-tw-sum"><span class="st-tw-lbl">实盘合计</span><b>' + fmtNum(it.actual_qty) + '</b>' +
            (it.counted ? '' : '<span class="st-un">未盘</span>') + '</div>' +
            '<div class="st-diff' + diffCls + '">' + diffTxt + '</div></div>' +
          '<div class="st-rooms-ro">' + (tags || '<span class="st-rc-none">未盘</span>') + '</div>' +
          '</div>';
        return;
      }
      html += '<div class="st-row st-row-tw" data-sid="' + it.id + '" data-book="' + it.book_qty + '">' +
        '<div class="st-tw-top">' + itemHead +
          '<div class="st-tw-sum"><span class="st-tw-lbl">实盘合计</span><b class="st-tw-actual">未盘</b>' +
          '<span class="st-diff"></span></div></div>' +
        '<div class="st-rooms">' + rooms.map(function (rm) {
          var v = rc[rm];
          return '<label class="st-room"><span>' + esc(rm) + '</span>' +
            '<input class="st-room-in field-input" data-room="' + esc(rm) + '" type="number" step="1" min="0" inputmode="numeric" placeholder="0" value="' +
            (v === undefined || v === null || v === '' ? '' : v) + '"></label>';
        }).join('') + '</div>' +
        '</div>';
    });
    html += '</div>';
    if (!done) {
      html += '<div class="st-live" id="stLiveSum"></div>';
    } else {
      html += '<div class="st-summary"><span>已盘 <b>' + (st.counted_count || 0) + '</b> / ' +
        (st.item_count || st.items.length) + ' 项</span>' +
        '<span>盘盈 <b class="profit">+' + fmtNum(st.profit_qty) + (money ? ' / ¥' + fmtMoney(st.profit_value) : '') + '</b></span>' +
        '<span>盘亏 <b class="loss">-' + fmtNum(st.loss_qty) + (money ? ' / ¥' + fmtMoney(st.loss_value) : '') + '</b></span></div>';
    }
    if (!done) {
      html += '<div class="form-row" style="margin-top:10px"><label>备注</label><input id="stDetailNote" class="field-input" value="' +
        esc(st.note || '') + '" placeholder="可选，如 月末盘点"></div>';
      html += '<p class="settle-tip">' + (isTw ? '录入各厅房实盘数后系统自动汇总合计与盈亏；' : '录入实盘数量；') +
        '点“完成盘点”后按实盘数调整库存，盘盈/盘亏自动生成流水，单据永久留痕、不可再修改。</p>';
    } else if (st.note) {
      html += '<div class="st-note">备注：' + esc(st.note) + '</div>';
    }
    $('stDetailBody').innerHTML = html;

    var foot = '';
    if (done) {
      foot = '<a class="btn btn-ghost" href="/api/stocktakes/' + st.id + '/export" download>导出 CSV</a>' +
        '<button class="btn btn-primary" data-close="stDetailModal">关闭</button>';
    } else {
      if (IS_ADMIN) foot += '<button class="btn btn-ghost" id="stDeleteBtn">删除</button>';
      foot += '<button class="btn btn-ghost" id="stSaveBtn">保存草稿</button>' +
        '<button class="btn btn-primary" id="stConfirmBtn">完成盘点</button>';
    }
    $('stDetailFoot').innerHTML = foot;
    if (!done) {
      var rowsBox = $('stDetailBody').querySelector('.st-rows');
      if (rowsBox) {
        rowsBox.addEventListener('input', function (e) {
          var t = e.target;
          if (!t || !t.classList) return;
          var row = t.closest ? t.closest('.st-row') : null;
          if (!row) return;
          if (t.classList.contains('st-room-in')) { paintTwRow(row); updateStLive(); }
          else if (t.classList.contains('st-actual')) { paintLiquorRow(row); updateStLive(); }
        });
      }
      if (isTw && rowsBox) {
        Array.prototype.forEach.call(rowsBox.querySelectorAll('.st-row-tw'), paintTwRow);
      }
      updateStLive();
      $('stSaveBtn').addEventListener('click', function () { submitStocktake(false); });
      $('stConfirmBtn').addEventListener('click', function () { submitStocktake(true); });
      if ($('stDeleteBtn')) $('stDeleteBtn').addEventListener('click', function () {
        if (!confirm('确定删除这张盘点草稿？')) return;
        api('/api/stocktakes/' + st.id, { method: 'DELETE' }).then(function () {
          closeModal('stDetailModal');
          toast('已删除');
          stockState.list = [];
          loadStocktakes();
        }).catch(function (e) { toast(e.message); });
      });
    }
    openModal('stDetailModal');
  }

  function collectStocktakeItems() {
    var out = [];
    var st = stockState.current;
    var isTw = st && st.kind === 'tableware';
    var rows = $('stDetailBody').querySelectorAll('.st-row');
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      var sid = parseInt(row.getAttribute('data-sid'), 10);
      if (isTw) {
        var rc = {};
        var inps = row.querySelectorAll('.st-room-in');
        for (var k = 0; k < inps.length; k++) {
          var raw = (inps[k].value || '').trim();
          if (raw === '') continue;
          if (!/^\d+$/.test(raw)) throw new Error('厅房实盘数量必须是非负整数');
          rc[inps[k].getAttribute('data-room')] = parseInt(raw, 10);
        }
        out.push({ id: sid, room_counts: rc });
      } else {
        var inp = row.querySelector('.st-actual');
        if (!inp) continue;
        var v = (inp.value || '').trim();
        if (v === '') continue;
        if (!/^\d+$/.test(v)) throw new Error('实盘数量必须是非负整数');
        out.push({ id: sid, actual_qty: parseInt(v, 10) });
      }
    }
    return out;
  }

  function submitStocktake(confirmDone) {
    var st = stockState.current;
    if (!st) return;
    var items;
    try { items = collectStocktakeItems(); } catch (e) { toast(e.message); return; }
    if (confirmDone) {
      if (!items.length) { toast('请至少录入一项实盘数量'); return; }
      if (!confirm('完成盘点后将按实盘数调整库存并生成盘盈/盘亏流水，而且不能再修改。确定？')) return;
    }
    var noteEl = $('stDetailNote');
    var payload = { items: items, note: noteEl ? noteEl.value.trim() : (st.note || '') };
    var url = '/api/stocktakes/' + st.id + (confirmDone ? '/confirm' : '');
    api(url, { method: confirmDone ? 'POST' : 'PUT', body: payload }).then(function (res) {
      toast(confirmDone ? '盘点完成，库存已调整' : '草稿已保存');
      stockState.list = [];
      loadStocktakes();
      openStocktakeDetail(res.stocktake);
      if (confirmDone) {
        if (CAN_MANAGE) loadItems();
        if (CAN_SETTLE) loadTableware();
      }
    }).catch(function (e) { toast(e.message); });
  }

  /* ================= v5：餐具库存（结算员 / 管理员） ================= */
  var tablewareState = { items: [], locations: [], logs: [], editPhoto: '', stockItem: null, stockType: 'in' };

  function loadTableware() {
    api('/api/tableware').then(function (res) {
      tablewareState.items = res.items || [];
      tablewareState.locations = (res.meta && res.meta.locations) || [];
      renderTableware(res.stats || {});
      fillTwLocations();
    }).catch(function (e) { toast(e.message); });
    api('/api/tableware/logs').then(function (res) {
      tablewareState.logs = res.logs || [];
      renderTablewareLogs();
    }).catch(function () { /* 忽略 */ });
  }

  function fillTwLocations() {
    var list = $('twLocList');
    if (!list) return;
    var locs = (tablewareState.locations || []).slice();
    tablewareState.items.forEach(function (x) {
      if (x.location && locs.indexOf(x.location) < 0) locs.push(x.location);
    });
    list.innerHTML = locs.map(function (l) { return '<option value="' + esc(l) + '"></option>'; }).join('');
  }

  function renderTableware(stats) {
    $('twStats').innerHTML = '<span class="tw-stat">种类 <b>' + (stats.total_sku || 0) + '</b></span>' +
      '<span class="tw-stat">总数 <b>' + fmtNum(stats.total_qty || 0) + '</b></span>' +
      '<span class="tw-stat' + (stats.low_count ? ' warn' : '') + '">低库存 <b>' + (stats.low_count || 0) + '</b></span>';
    var box = $('twList');
    if (!tablewareState.items.length) {
      box.innerHTML = '<div class="empty-state"><svg class="empty-icon"><use href="#i-cup"></use></svg>' +
        '<p>暂无餐具</p><p class="empty-sub">点上方“添加餐具”开始</p></div>';
      return;
    }
    box.innerHTML = tablewareState.items.map(function (it) {
      var thumb = it.photo
        ? '<a class="item-thumb" href="' + esc(it.photo) + '" target="_blank" rel="noopener"><img src="' + esc(it.photo) + '" alt="餐具照片" loading="lazy"></a>'
        : '<div class="item-thumb placeholder">' + icon('cup') + '</div>';
      var meta = [];
      if (it.category) meta.push('<span class="tag">' + esc(it.category) + '</span>');
      if (it.spec) meta.push('<span>规格 ' + esc(it.spec) + '</span>');
      if (it.location) meta.push('<span>' + icon('pin') + esc(it.location) + '</span>');
      var lowTag = it.low ? '<span class="tag low-tag">低库存 ≤' + fmtNum(it.low_stock_threshold) + '</span>' : '';
      return '<div class="item-card' + (it.low ? ' low' : '') + '">' +
        '<div class="item-top">' + thumb +
          '<div class="item-main"><div class="item-name">' + esc(it.name) + '</div>' +
            '<div class="item-meta">' + meta.join('') + lowTag + '</div></div>' +
          '<div class="item-qty"><span class="qty-num">' + fmtNum(it.quantity) + '</span>' +
            '<span class="qty-unit">' + esc(it.unit) + '</span></div>' +
        '</div>' +
        '<div class="item-actions">' +
          '<button class="act-in" data-tw-act="in" data-id="' + it.id + '">' + icon('up') + '入库</button>' +
          '<button class="act-out" data-tw-act="out" data-id="' + it.id + '">' + icon('down') + '领用</button>' +
          '<button class="act-edit" data-tw-act="edit" data-id="' + it.id + '">' + icon('edit') + '编辑</button>' +
        '</div></div>';
    }).join('');
  }

  function renderTablewareLogs() {
    var box = $('twLogs');
    if (!tablewareState.logs.length) {
      box.innerHTML = '<div class="tw-log-empty">暂无变动记录</div>';
      return;
    }
    box.innerHTML = tablewareState.logs.slice(0, 20).map(function (l) {
      var txt, cls;
      if (l.action === 'in') { txt = '入库 +' + fmtNum(l.quantity); cls = 'profit'; }
      else if (l.action === 'out') { txt = '领用 -' + fmtNum(l.quantity); cls = 'loss'; }
      else {
        var d = (l.after || 0) - (l.before || 0);
        txt = '盘点 ' + (d > 0 ? '+' : '') + fmtNum(d); cls = d > 0 ? 'profit' : (d < 0 ? 'loss' : '');
      }
      return '<div class="tw-log"><span class="tw-log-name">' + esc(l.item_name) + '</span>' +
        '<span class="tw-log-act ' + cls + '">' + txt + '</span>' +
        '<span class="tw-log-time">' + esc(l.created_at) + ' · ' + esc(l.operator) + '</span></div>';
    }).join('');
  }

  function renderTwPhoto() {
    var box = $('twPhotoBox');
    var html = '';
    if (tablewareState.editPhoto) {
      html += '<div class="ph-item"><img src="' + esc(tablewareState.editPhoto) + '" alt="餐具照片">' +
        '<button type="button" class="ph-del" id="twPhotoDel">✕</button></div>';
    }
    html += '<button type="button" class="ph-add" id="twPhotoAdd">' + icon('camera') +
      '<span>' + (tablewareState.editPhoto ? '更换照片' : '拍照/选图') + '</span></button>';
    box.innerHTML = html;
    $('twPhotoAdd').addEventListener('click', function () { $('twPhotoInput').click(); });
    var del = $('twPhotoDel');
    if (del) del.addEventListener('click', function () { tablewareState.editPhoto = ''; renderTwPhoto(); });
  }

  function openTwEdit(item) {
    tablewareState.editPhoto = (item && item.photo) || '';
    $('twEditTitle').textContent = item ? '编辑餐具' : '添加餐具';
    $('twEditId').value = item ? item.id : '';
    $('tw_name').value = item ? item.name : '';
    $('tw_category').value = (item && item.category) || '其他';
    $('tw_unit').value = item ? (item.unit || '个') : '个';
    $('tw_spec').value = item ? (item.spec || '') : '';
    $('tw_location').value = item ? (item.location || '') : '';
    $('tw_quantity').value = item ? item.quantity : 0;
    $('tw_threshold').value = item ? item.low_stock_threshold : 0;
    $('tw_note').value = item ? (item.note || '') : '';
    $('twDeleteBtn').style.display = item ? 'block' : 'none';
    fillTwLocations();
    renderTwPhoto();
    openModal('twEditModal');
  }

  function saveTwEdit() {
    var id = $('twEditId').value;
    var payload = {
      name: $('tw_name').value.trim(),
      category: $('tw_category').value.trim(),
      unit: $('tw_unit').value.trim() || '个',
      spec: $('tw_spec').value.trim(),
      location: $('tw_location').value.trim(),
      quantity: $('tw_quantity').value,
      low_stock_threshold: $('tw_threshold').value || '0',
      photo: tablewareState.editPhoto || '',
      note: $('tw_note').value.trim()
    };
    if (!payload.name) { toast('请填写名称'); return; }
    if (!/^\d+$/.test(String(payload.quantity).trim()) || !/^\d+$/.test(String(payload.low_stock_threshold).trim())) {
      toast('数量、低库存阈值必须为整数'); return;
    }
    var req = id ? api('/api/tableware/' + id, { method: 'PUT', body: payload })
                 : api('/api/tableware', { method: 'POST', body: payload });
    req.then(function () {
      closeModal('twEditModal');
      toast(id ? '已保存' : '已添加');
      loadTableware();
    }).catch(function (e) { toast(e.message); });
  }

  function deleteTw() {
    var id = $('twEditId').value;
    if (!id) return;
    if (!confirm('确定删除该餐具条目？')) return;
    api('/api/tableware/' + id, { method: 'DELETE' }).then(function () {
      closeModal('twEditModal');
      toast('已删除');
      loadTableware();
    }).catch(function (e) { toast(e.message); });
  }

  function openTwStock(item, type) {
    tablewareState.stockItem = item;
    tablewareState.stockType = type;
    $('twStockTitle').textContent = type === 'in' ? '餐具入库' : '餐具领用';
    $('twStockTarget').innerHTML = bigPhotoHtml(item.photo, item.name, '暂无餐具照片，可在“编辑”里补拍') +
      '<div class="st-name">' + esc(item.name) + '</div>' +
      '<div class="st-cur">当前库存：' + fmtNum(item.quantity) + ' ' + esc(item.unit) + '</div>' +
      '<div class="st-check-hint">请核对实物与上方照片是否为同一款餐具</div>';
    $('tw_s_quantity').value = '';
    $('tw_s_note').value = '';
    $('twStockConfirm').textContent = type === 'in' ? '确认入库' : '确认领用';
    $('twStockConfirm').className = 'btn ' + (type === 'in' ? 'btn-primary' : 'btn-danger');
    openModal('twStockModal');
  }

  function confirmTwStock() {
    var raw = ($('tw_s_quantity').value || '').trim();
    if (!/^\d+$/.test(raw) || parseInt(raw, 10) <= 0) { toast('数量必须是正整数'); return; }
    api('/api/tableware/' + tablewareState.stockItem.id + '/stock', {
      method: 'POST',
      body: { type: tablewareState.stockType, quantity: parseInt(raw, 10), note: $('tw_s_note').value.trim() }
    }).then(function () {
      closeModal('twStockModal');
      toast(tablewareState.stockType === 'in' ? '入库成功' : '领用成功');
      loadTableware();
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

    // 商品照片点击放大（入库、出库单、结算、审核、盘点通用）
    document.addEventListener('click', function (e) {
      var z = e.target && e.target.closest ? e.target.closest('[data-zoom]') : null;
      if (!z) return;
      e.preventDefault();
      openPhotoViewer(z.getAttribute('data-zoom'), z.getAttribute('data-zoom-cap'));
    });
    $('photoViewerClose').addEventListener('click', closePhotoViewer);
    $('photoViewer').addEventListener('click', function (e) {
      if (e.target === $('photoViewer')) closePhotoViewer();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && $('photoViewer').classList.contains('show')) closePhotoViewer();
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
    // 追加酒水（待扣库单据）
    $('ap_addRow').addEventListener('click', function () {
      var cat = CATEGORIES.find(function (c) {
        return orderState.allItems.some(function (it) { return it.category === c; });
      }) || CATEGORIES[0] || '酒水';
      var firstItem = orderState.allItems.find(function (it) { return it.category === cat; });
      orderState.appendRows.push({
        item_id: firstItem ? firstItem.id : null,
        category: cat,
        out_qty: 1,
        unit: firstItem ? firstItem.unit : '瓶'
      });
      renderAppendRows();
    });
    $('ap_saveBtn').addEventListener('click', submitAppend);
    $('ap_signClear').addEventListener('click', function () {
      appendSign.hasInk = false;
      appendSign.drawing = false;
      setupAppendSignPad();
    });
    $('oe_mealUnit').addEventListener('input', function () { renderUnitChips(); });
    bindSignPad();
    $('settleConfirm').addEventListener('click', confirmSettle);

    // 费用结算：餐标 / 人数 / 其他费用 / 结算类型
    $('fee_standard').addEventListener('input', function () {
      orderState.feeStandard = this.value === '' ? 0 : Number(this.value);
      updateSettleSummary();
    });
    $('fee_headcount').addEventListener('input', function () {
      orderState.feeHeadcount = parseInt(this.value, 10) || 0;
      updateSettleSummary();
    });
    $('fee_addOther').addEventListener('click', function () {
      if (orderState.feeOthers.length >= 20) { toast('最多添加 20 项其他费用'); return; }
      orderState.feeOthers.push({ name: '', amount: '' });
      renderOtherFees();
      updateSettleSummary();
    });
    $('fee_billingChips').addEventListener('click', function (e) {
      var chip = e.target && e.target.closest ? e.target.closest('.sel-chip') : null;
      if (!chip) return;
      orderState.billingType = chip.getAttribute('data-billing') || '';
      renderBillingChips();
    });

    // 审核结算
    $('reviewReject').addEventListener('click', function () { submitReview('reject'); });
    $('reviewApprove').addEventListener('click', function () { submitReview('approve'); });

    // 出库单筛选：日期 / 厅房
    $('orderDateFilter').value = orderState.date || '';
    $('orderDateFilter').addEventListener('change', function () {
      orderState.date = this.value;
      orderState.orders = [];
      loadOrders();
    });
    $('orderRoomFilter').addEventListener('change', function () {
      orderState.roomFilter = this.value;
      orderState.orders = [];
      loadOrders();
    });
    $('orderFilterClear').addEventListener('click', function () {
      orderState.date = '';
      orderState.roomFilter = '';
      $('orderDateFilter').value = '';
      $('orderRoomFilter').value = '';
      orderState.orders = [];
      loadOrders();
    });

    // 结算单 日 / 周 / 月 汇总
    $('reportBtn').addEventListener('click', openReport);
    $('reportDate').addEventListener('change', function () {
      if (!this.value) return;
      reportState.anchor = this.value;
      loadReport();
    });
    $('reportPeriodBar').addEventListener('click', function (e) {
      var chip = e.target && e.target.closest ? e.target.closest('[data-period]') : null;
      if (!chip) return;
      var p = chip.getAttribute('data-period');
      if (p === reportState.period) return;
      reportState.period = p;
      syncReportUI();
      loadReport();
    });

    // v1.0.4：登记明细页的管理员确认大按钮（无需切到统计汇总页）
    $('otAdminConfirmBtn').addEventListener('click', function () {
      var pending = (otState.days || []).filter(function (d) { return d.status === 'pending'; });
      openOtDay(pending.length ? pending[0].date : todayStr());
    });
    // v1.0.1：日加补贴（人员名单 / 登记 / 每日汇总表）
    $('otAddBtn').addEventListener('click', function () { openOtEdit(null); });
    $('otMonth').addEventListener('change', function () {
      if (this.value) { otState.month = this.value; loadOvertime(); }
    });
    $('otKeyword').addEventListener('input', function () {
      otState.keyword = this.value.trim();
      clearTimeout(otState.timer);
      otState.timer = setTimeout(loadOvertime, 220);
    });
    $('otExportBtn').addEventListener('click', function () {
      location.href = '/api/overtime/export?month=' + encodeURIComponent(otState.month) +
        '&keyword=' + encodeURIComponent(otState.keyword || '');
    });
    $('otSubTabs').addEventListener('click', function (e) {
      var chip = e.target && e.target.closest ? e.target.closest('[data-ottab]') : null;
      if (!chip) return;
      otState.sub = chip.getAttribute('data-ottab') || 'records';
      renderOtSubTab();
    });
    $('otRosterBtn').addEventListener('click', function () {
      openModal('otRosterModal');
      loadOtPersons();
      setTimeout(function () { try { $('otRosterInput').focus(); } catch (e) {} }, 200);
    });
    $('otRosterAddBtn').addEventListener('click', addOtPerson);
    $('otRosterInput').addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); addOtPerson(); }
    });
    $('otRosterList').addEventListener('click', function (e) {
      var b = e.target && e.target.closest ? e.target.closest('[data-otp-del]') : null;
      if (b) deleteOtPerson(parseInt(b.getAttribute('data-otp-del'), 10));
    });
    $('otTypeChips').addEventListener('click', function (e) {
      var chip = e.target && e.target.closest ? e.target.closest('[data-ottype]') : null;
      if (!chip) return;
      otState.editType = chip.getAttribute('data-ottype');
      otSyncType();
      otCalcPreview();
    });
    ['ot_start', 'ot_end'].forEach(function (id) {
      $(id).addEventListener('input', otCalcPreview);
      $(id).addEventListener('change', otCalcPreview);
    });
    $('otPersonChips').addEventListener('click', function (e) {
      var b = e.target && e.target.closest ? e.target.closest('[data-otname]') : null;
      if (!b) return;
      var nm = b.getAttribute('data-otname');
      var i = otState.selected.indexOf(nm);
      if (i >= 0) otState.selected.splice(i, 1); else otState.selected.push(nm);
      otRefreshPersonChips();
      otCalcPreview();
    });
    $('otPersonHint').addEventListener('click', function (e) {
      var b = e.target && e.target.closest ? e.target.closest('#otGoRoster') : null;
      if (!b) return;
      openModal('otRosterModal');
      loadOtPersons();
      setTimeout(function () { try { $('otRosterInput').focus(); } catch (er) {} }, 200);
    });
    $('otSaveBtn').addEventListener('click', saveOt);
    $('otList').addEventListener('click', function (e) {
      var el = e.target && e.target.closest ? e.target.closest('[data-ot-edit],[data-ot-del],[data-ot-day]') : null;
      if (!el) return;
      if (el.hasAttribute('data-ot-del')) { deleteOtBatch(el.getAttribute('data-ot-del')); return; }
      if (el.hasAttribute('data-ot-edit')) { openOtEdit(el.getAttribute('data-ot-edit')); return; }
      openOtDay(el.getAttribute('data-ot-day'));
    });
    $('otDayBox').addEventListener('click', function (e) {
      var row = e.target && e.target.closest ? e.target.closest('[data-ot-day]') : null;
      if (row) openOtDay(row.getAttribute('data-ot-day'));
    });
    $('deductConfirm').addEventListener('click', submitDeduct);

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

    // v5：商品照片 / 临期预警 / 盘点 / 餐具
    $('itemPhotoInput').addEventListener('change', function () {
      var file = this.files && this.files[0];
      this.value = '';
      if (!file) return;
      compressImage(file).then(function (url) {
        if (!url) { toast('照片读取失败，请重新选择'); return; }
        state.itemPhoto = url;
        renderItemPhoto();
      });
    });
    $('expireBanner').addEventListener('click', toggleExpireOnly);
    $('statExpireCard').addEventListener('click', toggleExpireOnly);
    $('statLowCard').addEventListener('click', toggleLowOnly);
    $('stNewBtn').addEventListener('click', openStCreate);
    $('stScopeChips').addEventListener('click', function (e) {
      var chip = e.target && e.target.closest ? e.target.closest('.sel-chip') : null;
      if (!chip) return;
      stockState.scope = chip.getAttribute('data-scope') || 'all';
      Array.prototype.forEach.call(this.querySelectorAll('.sel-chip'), function (b) {
        b.classList.toggle('active', b === chip);
      });
      $('stCatRow').style.display = stockState.scope === 'category' ? 'block' : 'none';
    });
    $('stCatSelect').addEventListener('change', function () { stockState.category = this.value; });
    $('stCreateOk').addEventListener('click', submitStCreate);
    $('stKindBar').addEventListener('click', function (e) {
      var chip = e.target && e.target.closest ? e.target.closest('[data-stkind]') : null;
      if (!chip) return;
      var k = chip.getAttribute('data-stkind');
      if (k === stockState.kind) return;
      stockState.kind = k;
      stockState.list = [];
      syncStKindBar();
      loadStocktakes();
    });
    $('twAddBtn').addEventListener('click', function () { openTwEdit(null); });
    $('twStocktakeBtn').addEventListener('click', function () {
      stockState.kind = 'tableware';
      stockState.list = [];
      switchTab('stocktake');
    });
    $('twList').addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('[data-tw-act]') : null;
      if (!btn) return;
      var id = parseInt(btn.getAttribute('data-id'), 10);
      var item = tablewareState.items.find(function (x) { return x.id === id; });
      if (!item) return;
      var act = btn.getAttribute('data-tw-act');
      if (act === 'edit') openTwEdit(item);
      else openTwStock(item, act);
    });
    $('twSaveBtn').addEventListener('click', saveTwEdit);
    $('twDeleteBtn').addEventListener('click', deleteTw);
    $('twPhotoInput').addEventListener('change', function () {
      var file = this.files && this.files[0];
      this.value = '';
      if (!file) return;
      compressImage(file).then(function (url) {
        if (!url) { toast('照片读取失败，请重新选择'); return; }
        tablewareState.editPhoto = url;
        renderTwPhoto();
      });
    });
    $('twStockConfirm').addEventListener('click', confirmTwStock);
    Array.prototype.forEach.call(document.querySelectorAll('[data-twqty]'), function (b) {
      b.addEventListener('click', function () { $('tw_s_quantity').value = b.getAttribute('data-twqty'); });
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

    $('updateActions').addEventListener('click', function (e) {
      var btn = e.target.closest('#upInstallBtn, #upRecheckBtn');
      if (!btn) return;
      if (btn.id === 'upRecheckBtn') { loadAppUpdate(); return; }
      if (btn.id === 'upInstallBtn') {
        var rel = appUpdateState.info && appUpdateState.info.release;
        if (!rel || appUpdateState.busy) return;
        if (!window.QinShiBanApp || typeof window.QinShiBanApp.downloadAndInstall !== 'function') {
          toast('当前 App 不支持应用内安装，请使用浏览器下载');
          return;
        }
        appUpdateState.busy = true;
        $('updateProgress').style.display = 'block';
        $('updateBar').style.width = '0%';
        $('updateProgressText').textContent = '正在连接服务器…';
        try {
          window.QinShiBanApp.downloadAndInstall(rel.download_url, rel.file_name);
        } catch (err) {
          appUpdateState.busy = false;
          window.QinShiBanUpdate.onError(err.message || '无法启动下载');
        }
      }
    });

    $('menuBtn').addEventListener('click', function () { switchTab('settings'); });
  }

  /* ---------- 软件更新：应用内检查版本 / 下载安装 APK ---------- */
  var APP_VER_RE = /Qinshiban\/(\d+(?:\.\d+){1,3})/i;
  var appUpdateState = { info: null, busy: false };

  window.QinShiBanUpdate = {
    onProgress: function (p) {
      var pct = Math.max(0, Math.min(100, Number(p) || 0));
      $('updateProgress').style.display = 'block';
      $('updateBar').style.width = pct + '%';
      $('updateProgressText').textContent = '正在下载安装包 ' + Math.round(pct) + '%';
    },
    onReady: function () {
      $('updateBar').style.width = '100%';
      $('updateProgressText').textContent = '下载完成，正在打开安装界面…';
      appUpdateState.busy = false;
      toast('下载完成，请在系统提示中确认安装');
    },
    onError: function (msg) {
      $('updateProgress').style.display = 'none';
      appUpdateState.busy = false;
      toast('更新失败：' + (msg || '未知错误'));
    }
  };

  function fmtApkSize(n) {
    return n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
  }

  function loadAppUpdate() {
    var cv = (APP_VER_RE.exec(navigator.userAgent || '') || [])[1] || '';
    api('/api/app/version?client_version=' + encodeURIComponent(cv)).then(function (info) {
      appUpdateState.info = info;
      renderAppUpdate();
    }).catch(function (e) {
      $('updateCard').innerHTML = '<div class="up-title">检查更新失败</div><div class="up-sub">' + esc(e.message || '网络异常') + '</div>';
      $('updateActions').innerHTML = '<button class="btn btn-ghost btn-block" id="upRecheckBtn">重新检查</button>';
    });
  }

  function renderAppUpdate() {
    var info = appUpdateState.info;
    if (!info) return;
    var rel = info.release;
    var cur = info.client_is_app ? ('安卓 App v' + (info.client_version || '')) : '浏览器访问';
    if (!rel) {
      $('updateCard').innerHTML = '<div class="up-title">暂无可下载安装包</div><div class="up-sub">当前：' + esc(cur) + '</div>';
      $('updateActions').innerHTML = '<button class="btn btn-ghost btn-block" id="upRecheckBtn">重新检查</button>';
      return;
    }
    var badge = info.has_update
      ? '<span class="up-badge new">有新版本</span>'
      : '<span class="up-badge ok">已是最新版</span>';
    $('updateCard').innerHTML =
      '<div class="up-title">' + badge + '<b>v' + esc(rel.version) + '</b>' +
        (rel.published_at ? '<span class="up-date">' + esc(rel.published_at) + '</span>' : '') + '</div>' +
      '<div class="up-sub">当前：' + esc(cur) + ' · 安装包 ' + fmtApkSize(rel.size) + '</div>' +
      '<div class="up-notes">' + esc(rel.notes) + '</div>';
    var btns = '';
    if (info.has_update) {
      if (window.QinShiBanApp && typeof window.QinShiBanApp.downloadAndInstall === 'function') {
        btns += '<button class="btn btn-primary btn-block btn-lg" id="upInstallBtn">下载并安装 v' + esc(rel.version) + '</button>';
      } else {
        btns += '<a class="btn btn-primary btn-block" href="' + esc(rel.download_url) + '">下载安装包 v' + esc(rel.version) + '</a>';
        if (info.client_is_app) {
          btns += '<div class="up-tip">当前 App 版本较旧，不支持应用内直接安装；请用手机浏览器打开本页面下载安装，或联系管理员获取安装包。</div>';
        }
      }
    }
    btns += '<button class="btn btn-ghost btn-block" id="upRecheckBtn">检查更新</button>';
    $('updateActions').innerHTML = btns;
  }

  /* ---------- 初始化 ---------- */
  renderUser();
  bind();
  loadMeta();
  if (IS_CASHIER || IS_KEEPER) {
    // 结算员 / 库管员（默认开屏页为出库单）直接进入出库单页
    switchTab('orders');
  } else {
    loadItems();
  }
})();
