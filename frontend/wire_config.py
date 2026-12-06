path = 'c:/Users/USER/OneDrive/Desktop/vs code for inferathon/themes/light/configure.html'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

config_js = '''
      function loadConfig() {
        fetch('http://localhost:8000/config', { timeout: 5000 })
        .then(function (r) { return r.json(); })
        .then(function (cfg) {
          if (!cfg) return;
          var thresholds = cfg.thresholds || {};
          var lowStockInput = document.querySelector('input[value="10"]');
          if (lowStockInput && thresholds.default_low_stock_threshold !== undefined) {
            lowStockInput.value = thresholds.default_low_stock_threshold;
          }
          var creditInput = document.querySelector('input[value="25,000"]');
          if (creditInput && thresholds.min_order_value !== undefined) {
            creditInput.value = 'Rs. ' + thresholds.min_order_value;
          }
        })
        .catch(function () {});
      }
      loadConfig();
'''

content = content.replace(
    '      function handleSaveSettings() {',
    config_js + '\n      function handleSaveSettings() {'
)

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Config & Metrics wired")