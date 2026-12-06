path = 'c:/Users/USER/OneDrive/Desktop/vs code for inferathon/themes/light/audit.html'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

js = '''
  <script>
    (function wireAudit() {
      var API_BASE = 'http://localhost:8000';
      var tbody = document.getElementById('audit-tbody');

      function loadAudit() {
        fetch(API_BASE + '/audit', { timeout: 5000 })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (!tbody || !data) return;
          tbody.innerHTML = '';
          if (!Array.isArray(data) || data.length === 0) {
            tbody.innerHTML = '<tr><td colspan="4" class="px-4 py-8 text-center text-light-on-surface-variant">No audit entries.</td></tr>';
            return;
          }
          data.slice(0, 30).forEach(function (a) {
            var row = document.createElement('tr');
            row.className = 'hover:bg-light-surface-container-low transition-colors duration-state-change ease-state-change';
            row.innerHTML = '<td class="px-4 py-3"><span class="font-mono text-mono-sm text-light-on-surface-variant tabular-nums">' + (a.created_at || '') + '</span></td>' +
              '<td class="px-4 py-3"><span class="font-body text-body-md text-light-on-surface">' + (a.step || a.event || '') + '</span></td>' +
              '<td class="px-4 py-3"><span class="font-mono text-mono-sm text-light-on-surface">' + (a.order_id || '') + '</span></td>' +
              '<td class="px-4 py-3"><span class="font-body text-body-sm text-light-on-surface-variant">' + (a.model_used || 'system') + '</span></td>';
            tbody.appendChild(row);
          });
        })
        .catch(function () {
          if (tbody) tbody.innerHTML = '<tr><td colspan="4" class="px-4 py-8 text-center text-light-on-surface-variant">Failed to load audit log.</td></tr>';
        });
      }
      loadAudit();
    })();
  </script>
</body>'''

content = content.replace('</body>', js)

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Audit Log JavaScript added")