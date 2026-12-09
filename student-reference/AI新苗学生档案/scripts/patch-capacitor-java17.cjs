const fs = require('node:fs')
const path = require('node:path')

const files = [
  'android/app/capacitor.build.gradle',
  'node_modules/@capacitor/android/capacitor/build.gradle',
  'node_modules/@capacitor/app/android/build.gradle',
  'node_modules/@capacitor/splash-screen/android/build.gradle',
  'node_modules/@capacitor/status-bar/android/build.gradle',
]

for (const relative of files) {
  const file = path.resolve(relative)
  if (!fs.existsSync(file)) continue
  const before = fs.readFileSync(file, 'utf8')
  const after = before.replaceAll('JavaVersion.VERSION_21', 'JavaVersion.VERSION_17')
  if (after !== before) fs.writeFileSync(file, after)
}
