import re

path = 'c:/Users/USER/OneDrive/Desktop/vs code for inferathon/themes/light/approv_queue.html'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

# 1. Add data attributes to first card buttons (ORD-1041)
content = content.replace(
    '<button type="button" class="px-gutter-md py-2 rounded bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface hover:bg-light-surface-container-low font-body text-label-lg transition-colors duration-state-change ease-state-change">Request advance</button>',
    '<button type="button" data-order-id="ORD-1041" data-action="reject" class="px-gutter-md py-2 rounded bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface hover:bg-light-surface-container-low font-body text-label-lg transition-colors duration-state-change ease-state-change">Request advance</button>'
)
content = content.replace(
    '<button type="button" class="px-gutter-md py-2 rounded bg-light-primary text-light-on-primary hover:bg-light-primary-container font-body text-label-lg transition-colors duration-state-change ease-state-change">Approve order</button>',
    '<button type="button" data-order-id="ORD-1041" data-action="approve" class="px-gutter-md py-2 rounded bg-light-primary text-light-on-primary hover:bg-light-primary-container font-body text-label-lg transition-colors duration-state-change ease-state-change">Approve order</button>'
)

# 2. Add data attributes to second card buttons (ORD-1039)
content = content.replace(
    '<button type="button" class="px-gutter-md py-2 rounded bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface hover:bg-light-surface-container-low font-body text-label-lg transition-colors duration-state-change ease-state-change">Ask buyer</button>',
    '<button type="button" data-order-id="ORD-1039" data-action="reject" class="px-gutter-md py-2 rounded bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface hover:bg-light-surface-container-low font-body text-label-lg transition-colors duration-state-change ease-state-change">Ask buyer</button>'
)
content = content.replace(
    '<button type="button" class="px-gutter-md py-2 rounded bg-light-primary text-light-on-primary hover:bg-light-primary-container font-body text-label-lg transition-colors duration-state-change ease-state-change">Confirm match</button>',
    '<button type="button" data-order-id="ORD-1039" data-action="approve" class="px-gutter-md py-2 rounded bg-light-primary text-light-on-primary hover:bg-light-primary-container font-body text-label-lg transition-colors duration-state-change ease-state-change">Confirm match</button>'
)

# 3. Add JavaScript before </body>
js = '''
  <script>
    (function wireApprovalButtons() {
      var API_BASE = 'http://localhost:8000';
      var buttons = document.querySelectorAll('button[data-order-id]');

      function showStatus(orderId, text, kind) {
        var div = document.getElementById('approval-status-' + orderId);
        if (!div) return;
        div.style.display = 'block';
        div.textContent = text;
        if (kind === 'success') {
          div.style.background = '#D7F8E7';
          div.style.color = '#003828';
          div.style.border = '1px solid #86EFAC';
        } else {
          div.style.background = '#FFDAD6';
          div.style.color = '#93000A';
          div.style.border = '1px solid #FCA5A5';
        }
        setTimeout(function () { div.style.display = 'none'; }, 5000);
      }

      buttons.forEach(function (btn) {
        btn.addEventListener('click', function () {
          var orderId = btn.getAttribute('data-order-id');
          var action = btn.getAttribute('data-action');
          var originalText = btn.textContent;
          btn.disabled = true;
          btn.textContent = 'Processing...';
          showStatus(orderId, '', 'success');

          fetch(API_BASE + '/orders/' + orderId + '/approve', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: action, approved_by: 'owner' })
          })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            btn.disabled = false;
            btn.textContent = originalText;
            if (data && !data.error) {
              showStatus(orderId, 'Order ' + orderId + ' ' + action + 'd successfully.', 'success');
            } else {
              showStatus(orderId, 'Failed: ' + (data && data.detail ? data.detail : JSON.stringify(data)), 'error');
            }
          })
          .catch(function (err) {
            btn.disabled = false;
            btn.textContent = originalText;
            showStatus(orderId, 'Error: ' + err.message, 'error');
          });
        });
      });
    })();
  </script>
</body>'''

content = content.replace('</body>', js)

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Approval Queue wired successfully")