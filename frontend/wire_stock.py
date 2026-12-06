path = 'c:/Users/USER/OneDrive/Desktop/vs code for inferathon/themes/light/stock.html'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

# Add restock form after the header section
restock_form = '''
        <!-- Restock Form -->
        <section class="bg-light-surface-container-lowest border border-light-outline-variant rounded-md p-gutter-lg flex flex-col gap-gutter-md">
          <header class="flex items-center justify-between gap-gutter-md">
            <h2 data-design-text-token="title-lg" class="font-body text-title-lg text-light-on-surface">Restock Inventory</h2>
          </header>
          <form id="restock-form" class="grid grid-cols-1 sm:grid-cols-4 gap-gutter-md">
            <div class="flex flex-col gap-gutter-xs">
              <span data-design-text-token="label-md" class="font-body text-label-md text-light-on-surface">SKU</span>
              <input type="text" id="restock-sku" placeholder="e.g. SKU-RICE-25" class="w-full rounded bg-light-surface-container-lowest border border-light-outline-variant px-3 py-2.5 font-body text-body-md text-light-on-surface focus:border-light-primary focus:ring-1 focus:ring-light-primary focus:outline-none">
            </div>
            <div class="flex flex-col gap-gutter-xs">
              <span data-design-text-token="label-md" class="font-body text-label-md text-light-on-surface">Quantity</span>
              <input type="number" id="restock-qty" placeholder="0" class="w-full rounded bg-light-surface-container-lowest border border-light-outline-variant px-3 py-2.5 font-body text-body-md text-light-on-surface tabular-nums focus:border-light-primary focus:ring-1 focus:ring-light-primary focus:outline-none">
            </div>
            <div class="flex flex-col gap-gutter-xs">
              <span data-design-text-token="label-md" class="font-body text-label-md text-light-on-surface">Supplier</span>
              <input type="text" id="restock-supplier" placeholder="e.g. Regional Distributor" class="w-full rounded bg-light-surface-container-lowest border border-light-outline-variant px-3 py-2.5 font-body text-body-md text-light-on-surface focus:border-light-primary focus:ring-1 focus:ring-light-primary focus:outline-none">
            </div>
            <div class="flex items-end">
              <button type="button" id="restock-btn" class="w-full inline-flex items-center justify-center gap-gutter-sm px-gutter-md py-2.5 rounded bg-light-primary text-light-on-primary hover:bg-light-primary-container transition-colors duration-state-change ease-state-change shrink-0">
                <span class="material-symbols-outlined text-title-md" aria-hidden="true">add</span>
                <span data-design-text-token="label-lg" class="font-body text-label-lg">Restock</span>
              </button>
            </div>
          </form>
          <div id="restock-status" style="margin-top:12px;padding:10px;border-radius:8px;font-size:14px;display:none;"></div>
        </section>
'''
content = content.replace(
    '<button type="button" class="inline-flex items-center justify-center gap-gutter-sm px-gutter-md py-2.5 rounded bg-light-primary text-light-on-primary hover:bg-light-primary-container transition-colors duration-state-change ease-state-change shrink-0">\n            <span class="material-symbols-outlined text-title-md" aria-hidden="true">add</span>\n            <span data-design-text-token="label-lg" class="font-body text-label-lg">Add SKU item</span>\n          </button>\n        </section>',
    '<button type="button" class="inline-flex items-center justify-center gap-gutter-sm px-gutter-md py-2.5 rounded bg-light-primary text-light-on-primary hover:bg-light-primary-container transition-colors duration-state-change ease-state-change shrink-0">\n            <span class="material-symbols-outlined text-title-md" aria-hidden="true">add</span>\n            <span data-design-text-token="label-lg" class="font-body text-label-lg">Add SKU item</span>\n          </button>\n        </section>' + restock_form
)

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Stock restock form added")