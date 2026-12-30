cask "carly-pet" do
  version "1.1.0"
  sha256 "0b28e28cd01c313b55da041ddfd972e5147e23d7708d2dc1e1173883ea22faf3"

  url "https://github.com/betizzel/carly-pet/releases/download/v#{version}/CarlyPet-macOS.zip"
  name "Carly Pet"
  desc "Animated desktop companion for Carly in Tern"
  homepage "https://github.com/betizzel/carly-pet"

  depends_on macos: :sonoma

  app "CarlyPet.app"

  caveats <<~EOS
    Chat requires an open Tern window with Carly configured.
    This app is ad-hoc signed, not notarized. macOS may block the first launch.
    See the project README for verification and build instructions.
  EOS
end
