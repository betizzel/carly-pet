cask "carly-pet" do
  version "1.0.0"
  sha256 "eadb3b88f0e57c2c5a62e25e748ab997f6069e06c4481ee2b063b1cc334daf8a"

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
