/* ---- 音 ----
   DECPS（ESC [ 音量 ; 長さ ; 音… , ~。DEC の VT520 の命令）とベル（\a）を、ブラウザの音の機能で
   鳴らす。数の意味は Windows Terminal と同じ: 音量 0〜7、長さは 1/32 秒ごと（255 まで）、音は
   1〜25 が C5〜C7 で 0 は休み。音は届いた順に、前の音の終わりから続けて鳴らす。
   ブラウザは、ページを触る前の音を許さない。それまでに届いた音は捨てる（後でまとめて鳴らさない） */
const SOUND_MAX = 600;                /* 先に並べておく長さの上限（秒） */
let audio = null, soundEnd = 0;       /* soundEnd は、並べた音の終わり（audio の時計） */
const sounding = new Set();

/* 出し直しの分（transport.js の replay）と、裏にいる間にたまった分（戻った直後に届く）は、
   鳴らす時を過ぎている */
let muteUntil = 0;
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) muteUntil = performance.now() + 1000;
});
function soundReady() {
  if (replay || performance.now() < muteUntil || !navigator.userActivation?.hasBeenActive) return false;
  if (!audio) audio = new AudioContext();
  if (audio.state === 'suspended') audio.resume();
  return true;
}

function tone(freq, start, sec, level) {
  const osc = audio.createOscillator(), gain = audio.createGain();
  const edge = Math.min(0.005, sec / 4);              /* 端で急に切ると、プツッと鳴る */
  osc.type = 'square';
  osc.frequency.value = freq;
  gain.gain.setValueAtTime(0, start);
  gain.gain.linearRampToValueAtTime(level, start + edge);
  gain.gain.setValueAtTime(level, start + sec - 2 * edge);
  gain.gain.linearRampToValueAtTime(0, start + sec - edge);
  osc.connect(gain).connect(audio.destination);
  osc.onended = () => {
    sounding.delete(osc);
    gain.disconnect();
    if (!sounding.size && audio.currentTime >= soundEnd) audio.suspend();   /* 静かな間は止めておく */
  };
  osc.start(start);
  osc.stop(start + sec);
  sounding.add(osc);
}

function stopSound() {
  for (const osc of sounding) osc.stop();
  soundEnd = 0;
}

term.parser.registerCsiHandler({intermediates: ',', final: '~'}, params => {
  const [vol = 0, len = 0, ...notes] = params;
  const sec = Math.min(len, 255) / 32, level = 0.1 * (Math.min(vol, 7) / 7) ** 2;
  if (!sec || !soundReady()) return true;
  for (const n of notes) {
    const start = Math.max(soundEnd, audio.currentTime + 0.01);
    if (start - audio.currentTime > SOUND_MAX) break;
    if (n > 0 && level) tone(440 * 2 ** ((Math.min(n, 25) + 71 - 69) / 12), start, sec, level);
    soundEnd = start + sec;
  }
  return true;
});

/* ベルは曲と重ねて鳴らす。続けて届いたら、鳴っている間のものは数えない */
let bellEnd = 0;
term.onBell(() => {
  if (!soundReady() || audio.currentTime < bellEnd) return;
  const start = audio.currentTime + 0.01;
  tone(800, start, 0.1, 0.04);
  bellEnd = start + 0.1;
});

/* Ctrl-C で曲も止める（Windows Terminal と同じ） */
term.onData(d => { if (d.includes('\x03')) stopSound(); });
