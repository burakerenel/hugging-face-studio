### macOS app (Apple Silicon)

Download the `.dmg`, open it and drag Hugging Face Studio into Applications. The first start installs PyTorch and the other libraries in a Terminal window (a few GB, a few minutes), then the app opens.

The app is not signed with an Apple Developer certificate, so macOS warns on the first start. On macOS 15 and later: try to open it once, then click **Open Anyway** in **System Settings > Privacy & Security**. On macOS 14 and earlier: Control-click the app, choose **Open**, then **Open** again. Or in Terminal: `xattr -dr com.apple.quarantine "/Applications/Hugging Face Studio.app"`
