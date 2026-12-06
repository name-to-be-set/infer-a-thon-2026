path = 'c:/Users/USER/OneDrive/Desktop/vs code for inferathon/themes/light/order.html'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

js = '''
  <script>
    (function wireOrders() {
      var API_BASE = 'http://localhost:8000';
      var tbody = document.getElementById('orders-tbody');

      function loadOrders() {
        fetch(API_BASE + '/orders', { timeout: 5000 })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (!tbody || !data) return;
          tbody.innerHTML = '';
          if (!Array.isArray(data) || data.length === 0) {
            tbody.innerHTML = '<tr><td colspan="6" class="px-4 py-8 text-center text-light-on-surface-variant">No orders yet.</td></tr>';
            return;
          }
          data.slice(0, 20).forEach(function (o) {
            var statusColor = '#808080';
            if (o.status === 'awaiting_approval') statusColor = '#F5A623';
            if (o.status === 'approved' || o.status === 'completed') statusColor = '#7ED321';
            if (o.status === 'rejected' || o.status === 'cancelled') statusColor = '#D0021B';
            if (o.status === 'on_hold') statusColor = '#F5A623';
            if (o.status === 'asking') statusColor = '#4A90D9';
            var row = document.createElement('tr');
            row.className = 'hover:bg-light-surface-container-low transition-colors duration-state-change ease-state-change';
            row.innerHTML = '<td class="px-4 py-3"><span class="font-mono text-mono-sm text-light-on-surface">' + o.id + '</span></td>' +
              '<td class="px-4 py-3"><span class="font-body text-body-md text-light-on-surface">' + (o.buyer || o.customer_id || 'Unknown') + '</span></td>' +
              '<td class="px-4 py-3"><span class="font-body text-body-sm text-light-on-surface-variant">View detail</span></td>' +
              '<td class="px-4 py-3"><span class="font-body text-label-md inline-flex items-center px-2.5 py-0.5 rounded-full" style="background:' + statusColor + ';color:#fff">' + o.status + '</span></td>' +
              '<td class="px-4 py-3 text-right"><span class="font-body text-body-md text-light-on-surface tabular-nums">Rs. ' + (o.total_value || 0) + '</span></td>' +
              '<td class="px-4 py-3 text-right"><button type="button" class="text-light-primary hover:underline font-body text-label-md">View</button></td>';
            tbody.appendChild(row);
          });
        })
        .catch(function () {
          if (tbody) tbody.innerHTML = '<tr><td colspan="6" class="px-4 py-8 text-center text-light-on-surface-variant">Failed to load orders.</td></tr>';
        });
      }
      loadOrders();
    })();
  </script>
</body>'''

content = content.replace('</body>', js)

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Order Tracker JavaScript added")