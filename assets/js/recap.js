const video = document.querySelector("video");
const play = document.querySelector(".play");
const tip = document.querySelector("#tip");

if (video.canPlayType("video/mp4")) {
  video.controls = false;
  play.hidden = false;
  play.addEventListener("click", () => {
    play.hidden = true;
    video.controls = true;
    video.focus();
    video.play().catch(() => { video.controls = true; });
  });
}
video.addEventListener("error", () => {
  play.hidden = true;
  tip.textContent = "Playback failed. Download the original to watch it on your device.";
  tip.hidden = false;
});
if (/Instagram/i.test(navigator.userAgent)) tip.hidden = false;
