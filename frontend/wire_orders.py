path = 'c:/Users/USER/OneDrive/Desktop/vs code for inferathon/themes/light/order.html'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

old_tbody = '''              <tbody class="divide-y divide-light-outline-variant">
                <tr class="hover:bg-light-surface-container-low transition-colors duration-state-change ease-state-change">
                  <td class="px-4 py-3"><span data-design-text-token="mono-sm" class="font-mono text-mono-sm text-light-on-surface">ORD-1042</span></td>
                  <td class="px-4 py-3"><span data-design-text-token="body-md" class="font-body text-body-md text-light-on-surface">Sharma Ji Kirana</span></td>
                  <td class="px-4 py-3"><span data-design-text-token="body-sm" class="font-body text-body-sm text-light-on-surface-variant">10x Tata Salt, 5x Fortune Oil</span></td>
                  <td class="px-4 py-3"><span data-design-text-token="label-md" class="inline-flex items-center px-2.5 py-0.5 rounded-full bg-success-container text-on-success-container font-body text-label-md">Dispatched</span></td>
                  <td class="px-4 py-3 text-right"><span data-design-text-token="body-md" class="font-body text-body-md text-light-on-surface tabular-nums">Rs. 4,250</span></td>
                  <td class="px-4 py-3 text-right"><button type="button" class="text-light-primary hover:underline font-body text-label-md">View</button></td>
                </tr>
                <tr class="hover:bg-light-surface-container-low transition-colors duration-state-change ease-state-change">
                  <td class="px-4 py-3"><span data-design-text-token="mono-sm" class="font-mono text-mono-sm text-light-on-surface">ORD-1041</span></td>
                  <td class="px-4 py-3"><span data-design-text-token="body-md" class="font-body text-body-md text-light-on-surface">Patel Provision Store</span></td>
                  <td class="px-4 py-3"><span data-design-text-token="body-sm" class="font-body text-body-sm text-light-on-surface-variant">25x Basmati Rice 25kg</span></td>
                  <td class="px-4 py-3"><span data-design-text-token="label-md" class="inline-flex items-center px-2.5 py-0.5 rounded-full bg-warning-container text-on-warning-container font-body text-label-md">Needs Approval</span></td>
                  <td class="px-4 py-3 text-right"><span data-design-text-token="body-md" class="font-body text-body-md text-light-on-surface tabular-nums">Rs. 18,500</span></td>
                  <td class="px-4 py-3 text-right"><button type="button" class="text-light-primary hover:underline font-body text-label-md">Review</button></td>
                </tr>
                <tr class="hover:bg-light-surface-container-low transition-colors duration-state-change ease-state-change">
                  <td class="px-4 py-3"><span data-design-text-token="mono-sm" class="font-mono text-mono-sm text-light-on-surface">ORD-1040</span></td>
                  <td class="px-4 py-3"><span data-design-text-token="body-md" class="font-body text-body-md text-light-on-surface">Gupta General Store</span></td>
                  <td class="px-4 py-3"><span data-design-text-token="body-sm" class="font-body text-body-sm text-light-on-surface-variant">8x Aashirvaad Atta 10kg</span></td>
                  <td class="px-4 py-3"><span data-design-text-token="label-md" class="inline-flex items-center px-2.5 py-0.5 rounded-full bg-light-secondary-container text-light-on-secondary-container font-body text-label-md">Packing</span></td>
                  <td class="px-4 py-3 text-right"><span data-design-text-token="body-md" class="font-body text-body-md text-light-on-surface tabular-nums">Rs. 3,120</span></td>
                  <td class="px-4 py-3 text-right"><button type="button" class="text-light-primary hover:underline font-body text-label-md">Mark Shipped</button></td>
                </tr>
              </tbody>'''

new_tbody = '''              <tbody id="orders-tbody" class="divide-y divide-light-outline-variant">
                <tr>
                  <td colspan="6" class="px-4 py-8 text-center text-light-on-surface-variant">Loading orders...</td>
                </tr>
              </tbody>'''

content = content.replace(old_tbody, new_tbody)

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Order Tracker tbody replaced")