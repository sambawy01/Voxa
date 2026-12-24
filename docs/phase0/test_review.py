from playwright.sync_api import sync_playwright
from pathlib import Path
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox','--disk-cache-size=1048576'])
 for width in [390,1200]:
  a=b.new_page(viewport={'width':width,'height':780})
  a.set_content(Path('Walkthrough.html').read_text())
  def click(s):a.locator(s).click(timeout=2000)
  if width==1200:click('#hosts button:last-child')
  click('#progs button:nth-child(2)');click('#takes button:nth-child(2)');click('#keep');click('#takes button:nth-child(3)')
  assert 'Kept · B' in a.inner_text('#status')
  click('#splice');click('#turn');assert '7, 8' in a.inner_text('#diff')
  a.select_option('select',label='Stale revision');assert a.is_disabled('#insert')
  a.select_option('select',label='Ready');click('#insert');click('#save');click('#undo');assert 'No bass' in a.inner_text('#lanes')
  click('#reopen');assert 'BBBBCCCC' in a.inner_text('#lanes')
  print(width,'passed, overflow',a.evaluate('document.body.scrollWidth-innerWidth'))
  a.close()
 b.close()
