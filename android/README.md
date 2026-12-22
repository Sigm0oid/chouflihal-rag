# Choufli Hal AI: from this folder to Google Play

## A. Build in Android Studio (easiest)
1. Install the latest Android Studio and open this folder. Let it sync; accept SDK 36 if asked.
2. Build > Generate Signed App Bundle / APK > Android App Bundle.
3. "Create new" keystore. Back up the file and passwords.
4. Choose "release". The .aab path is shown when it finishes.
5. Install on a phone first (Run button) and try search, the game and a YouTube link.

## B. Or build on GitHub
1. Push this folder to a PRIVATE repository.
2. keytool -genkeypair -v -keystore upload.jks -alias upload -keyalg RSA -keysize 2048 -validity 10000
3. base64 -w0 upload.jks   (macOS: base64 -i upload.jks)
4. Add repository secrets KEYSTORE_BASE64, KEYSTORE_PASSWORD, KEY_ALIAS, KEY_PASSWORD.
5. Actions > Build Play bundle > Run workflow, then download "play-bundle".
Never commit the keystore.

## Publish
1. Create a Play Console developer account.
2. Create the app, upload the .aab, keep Play App Signing on.
3. Fill in the listing (store/listing.md), content rating, data safety and privacy policy URL.
4. Personal accounts created after 13 Nov 2023: run a closed test with at least 12 testers
   for 14 days in a row, then apply for production.

## Before you submit
- Get written permission for the show's name and content, or rename. Play can reject or remove it.
- The package name app.chouflihal.ai cannot change after upload. Edit app/build.gradle first if you want another.
