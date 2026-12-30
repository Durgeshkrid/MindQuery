# QueryMind browser extension

The extension opens the QueryMind assistant in a separate browser-managed window, rather than a toolbar popup. The window stays open when focus moves to another tab or application. It closes only when the user selects the **×** close button or the browser window's native close control.

## Chrome and Edge

1. Extract the project ZIP.
2. Open the browser's extensions page.
3. Enable developer mode.
4. Choose **Load unpacked** and select the `browser-extension` directory.
5. Click the QueryMind toolbar icon. A standalone assistant window opens and remains open when it loses focus.
6. Use the **×** button in the QueryMind toolbar to close the window.
7. Use **Settings** to change the QueryMind web service URL.

Clicking the extension icon again focuses the existing QueryMind window instead of opening duplicates. The extension uses a Manifest V3 service worker and the existing public product assistant. The current project does not include an organization-specific sign-in integration.

To rebuild the package, run `python browser-extension/build.py` from the project root. The archive is written to `browser-extension/dist/querymind-extension.zip`.
