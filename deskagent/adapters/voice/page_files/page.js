"use strict";

const part = (id) => document.getElementById(id);
const say = (text) => { part("status").textContent = text; };

let line = null; // { peer, channel, microphone, pings }

function send(message) {
  if (line && line.channel.readyState === "open") line.channel.send(JSON.stringify(message));
}

function finish(text) {
  if (!line) return;
  clearInterval(line.pings);
  line.microphone.getTracks().forEach((track) => track.stop());
  line.peer.close();
  line = null;
  part("keypad").hidden = true;
  part("leave").hidden = true;
  say(text);
}

function told(message) {
  if (message.type === "keypad") {
    part("keypad").hidden = !message.on;
    if (message.on) part("digits").focus();
    else part("keypad").reset();
  } else if (message.type === "notice") {
    part("notice").textContent = message.text;
    part("notice").hidden = false;
  } else if (message.type === "ended") {
    // The last words are still playing, so the desk closes the connection a moment later.
    say("The call has ended.");
    part("leave").hidden = true;
  } else if (message.type === "signalling" && message.message?.type === "peerLeft") {
    finish("The call has ended.");
  }
}

function gathered(peer) {
  return new Promise((done) => {
    const check = () => { if (peer.iceGatheringState === "complete") done(); };
    peer.addEventListener("icegatheringstatechange", check);
    setTimeout(done, 3000);
    check();
  });
}

async function connect(microphone) {
  const peer = new RTCPeerConnection();
  const channel = peer.createDataChannel("desk");
  line = { peer, channel, microphone, pings: null };
  peer.addTrack(microphone.getAudioTracks()[0], microphone);
  peer.addEventListener("track", (event) => {
    if (event.track.kind === "audio") part("desk").srcObject = new MediaStream([event.track]);
  });
  peer.addEventListener("connectionstatechange", () => {
    if (peer.connectionState === "failed") finish("The line was lost.");
  });
  channel.addEventListener("message", (event) => told(JSON.parse(event.data)));
  channel.addEventListener("close", () => finish("The call has ended."));
  channel.addEventListener("open", () => {
    const ping = () => { if (channel.readyState === "open") channel.send("ping"); };
    ping();
    if (line) line.pings = setInterval(ping, 1000); // how the desk knows we are still here
    say("You are on the call. Speak when the desk has greeted you.");
  });

  await peer.setLocalDescription();
  await gathered(peer);
  const answer = await fetch("/offer", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ type: "offer", sdp: peer.localDescription.sdp }),
  });
  if (!answer.ok) {
    throw new Error(answer.status === 409 ? "Someone has already joined this call." : "The desk did not answer.");
  }
  await peer.setRemoteDescription(await answer.json());
}

part("join").addEventListener("click", async () => {
  part("join").disabled = true;
  say("Connecting…");
  let microphone;
  try {
    microphone = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch {
    say("The microphone is needed for this call. Allow it for this page, then join again.");
    part("join").disabled = false;
    return;
  }
  try {
    await connect(microphone);
    part("join").hidden = true;
    part("leave").hidden = false;
  } catch (error) {
    finish(error instanceof TypeError ? "The desk is not running." : error.message);
    part("join").disabled = false;
  }
});

part("keypad").addEventListener("submit", (event) => {
  event.preventDefault();
  send({ type: "digits", digits: part("digits").value });
  part("keypad").reset();
});

function leave() {
  send({ type: "leave" });
  finish("You have hung up.");
}

part("leave").addEventListener("click", leave);
window.addEventListener("pagehide", leave);
