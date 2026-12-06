path = 'c:/Users/USER/OneDrive/Desktop/vs code for inferathon/themes/light/stock.html'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

js = '''
  <script>
    (function wireStock() {
      var API_BASE = 'http://localhost:8000';
      var restockBtn = document.getElementById('restock-btn');
      var restockSku = document.getElementById('restock-sku');
      var restockQty = document.getElementById('restock-qty');
      var restockSupplier = document.getElementById('restock-supplier');
      var restockStatus = document.getElementById('restock-status');

      if (!restockBtn || !restockSku || !restockQty || !restockSupplier || !restockStatus) return;

      function showStatus(text, kind) {
        restockStatus.style.display = 'block';
        restockStatus.textContent = text;
        if (kind === 'success') {
          restockStatus.style.background = '#D7F8E7';
          restockStatus.style.color = '#003828';
          restockStatus.style.border = '1px solid #86EFAC';
        } else {
          restockStatus.style.background = '#FFDAD6';
          restockStatus.style.color = '#93000A';
          restockStatus.style.border = '1px solid #FCA5A5';
        }
        setTimeout(function () { restockStatus.style.display = 'none'; }, 5000);
      }

      function loadStock() {
        fetch(API_BASE + '/stock', { timeout: 5000 })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          var tbody = document.querySelector('table tbody');
          if (!tbody || !data) return;
          tbody.innerHTML = '';
          if (Array.isArray(data)) {
            data.forEach(function (item) {
              var row = document.createElement('tr');
              row.className = 'hover:bg-light-surface-container-low transition-colors duration-state-change ease-state-change';
              row.innerHTML = '<td class="px-4 py-3"><span class="font-mono text-mono-sm text-light-on-surface">' + (item.sku || '') + '</span></td>' +
                '<td class="px-4 py-3"><span class="font-body text-body-md text-light-on-surface">' + (item.name || '') + '</span></td>' +
                '<td class="px-4 py-3"><span class="font-body text-label-md inline-flex items-center px-2.5 py-0.5 rounded-full bg-success-container text-on-success-container">In Stock</span></td>' +
                '<td class="px-4 py-3 text-right"><span class="font-body text-body-md text-light-on-surface tabular-nums">' + (item.current_stock || item.stock || 0) + '</span></td>' +
                '<td class="px-4 py-3 text-right"><span class="font-body text-body-md text-light-on-surface tabular-nums">Rs. ' + (item.unit_price || item.price || 0) + '</span></td>';
              tbody.appendChild(row);
            });
          }
        })
        .catch(function () {});
      }
      loadStock();

      restockBtn.addEventListener('click', function () {
        var sku = restockSku.value.trim();
        var qty = restockQty.value.trim();
        var supplier = restockSupplier.value.trim();
        if (!sku || !qty) {
          showStatus('Please enter SKU and quantity.', 'error');
          return;
        }
        restockBtn.disabled = true;
        restockBtn.textContent = 'Restocking...';
        showStatus('', 'success');

        fetch(API_BASE + '/stock/' + sku + '/restock', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ quantity: parseFloat(qty), supplier: supplier || '', notes: '' })
        })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          restockBtn.disabled = false;
          restockBtn.textContent = 'Restock';
          if (data && data.stock) {
            showStatus('Restocked ' + sku + '. New stock: ' + data.stock.stock + '. ' + (data.message || ''), 'success');
            restockSku.value = '';
            restockQty.value = '';
            restockSupplier.value = '';
            loadStock();
          } else {
            showStatus('Failed: ' + (data && data.detail ? data.detail : JSON.stringify(data)), 'error');
          }
        })
        .catch(function (err) {
          restockBtn.disabled = false;
          restockBtn.textContent = 'Restock';
          showStatus('Error: ' + err.message, 'error');
        });
      });
    })();
  </script>
</body>'''

content = content.replace('</body>', js)

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Stock JavaScript added")