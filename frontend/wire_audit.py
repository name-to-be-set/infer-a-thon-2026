path = 'c:/Users/USER/OneDrive/Desktop/vs code for inferathon/themes/light/audit.html'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

old_tbody = '''                <tbody class="divide-y divide-light-outline-variant">
                  <tr class="hover:bg-light-surface-container-low transition-colors duration-state-change ease-state-change">
                    <td class="px-4 py-3"><span data-design-text-token="mono-sm" class="font-mono text-mono-sm text-light-on-surface-variant tabular-nums">10:42:18</span></td>
                    <td class="px-4 py-3"><span data-design-text-token="body-md" class="font-body text-body-md text-light-on-surface">Flagged order for credit limit review</span></td>
                    <td class="px-4 py-3"><span data-design-text-token="mono-sm" class="font-mono text-mono-sm text-light-on-surface">ORD-1041</span></td>
                    <td class="px-4 py-3"><span data-design-text-token="body-sm" class="font-body text-body-sm text-light-on-surface-variant">Order Agent</span></td>
                  </tr>
                  <tr class="hover:bg-light-surface-container-low transition-colors duration-state-change ease-state-change">
                    <td class="px-4 py-3"><span data-design-text-token="mono-sm" class="font-mono text-mono-sm text-light-on-surface-variant tabular-nums">10:15:04</span></td>
                    <td class="px-4 py-3"><span data-design-text-token="body-md" class="font-body text-body-md text-light-on-surface">Reserved 10x Tata Salt &amp; 5x Fortune Oil</span></td>
                    <td class="px-4 py-3"><span data-design-text-token="mono-sm" class="font-mono text-mono-sm text-light-on-surface">ORD-1042</span></td>
                    <td class="px-4 py-3"><span data-design-text-token="body-sm" class="font-body text-body-sm text-light-on-surface-variant">Stock Engine</span></td>
                  </tr>
                  <tr class="hover:bg-light-surface-container-low transition-colors duration-state-change ease-state-change">
                    <td class="px-4 py-3"><span data-design-text-token="mono-sm" class="font-mono text-mono-sm text-light-on-surface-variant tabular-nums">09:48:51</span></td>
                    <td class="px-4 py-3"><span data-design-text-token="body-md" class="font-body text-body-md text-light-on-surface">Verified UPI webhook receipt (Rs. 6,800)</span></td>
                    <td class="px-4 py-3"><span data-design-text-token="mono-sm" class="font-mono text-mono-sm text-light-on-surface">UPI409810332</span></td>
                    <td class="px-4 py-3"><span data-design-text-token="body-sm" class="font-body text-body-sm text-light-on-surface-variant">Payment Webhook</span></td>
                  </tr>
                </tbody>'''

new_tbody = '''                <tbody id="audit-tbody" class="divide-y divide-light-outline-variant">
                  <tr>
                    <td colspan="4" class="px-4 py-8 text-center text-light-on-surface-variant">Loading audit log...</td>
                  </tr>
                </tbody>'''

content = content.replace(old_tbody, new_tbody)

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Audit Log tbody replaced")