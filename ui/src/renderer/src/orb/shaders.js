// GPU programs for the orb.
//
// The vertex shader runs once per particle, every frame, on the GPU. For each
// state there is a function that answers "where would this particle be in that
// state?". The particle's real position is the weighted average of those
// answers. While changing state, one weight fades out as another fades in,
// which is what makes every transition smooth.
//
// State numbers match the order in states.js:
// 0 sleeping, 1 waking, 2 listening, 3 thinking,
// 4 tool,     5 speaking, 6 approval, 7 error, 8 alarm

export const vertexShader = /* glsl */ `
  uniform float uTime;           // seconds since start
  uniform float uSpin;           // ring rotation angle, added up in JavaScript
  uniform float uMic;            // smoothed mic level, 0..1
  uniform float uSpeech;         // smoothed speech level, 0..1
  uniform float uWakeAge;        // seconds since "waking" began
  uniform float uErrorAge;       // seconds since "error" began
  uniform float uWeights[9];     // how much of each state is showing (adds to 1)
  uniform float uBoot;           // 0 = scattered cloud, 1 = gathered into the orb
  uniform float uDensity;        // share of the particles that is drawn, 0..1
  uniform vec3  uToolTarget;     // where the tool icon is, in 3D
  uniform float uPointSize;      // particle size in world units
  uniform float uPixelHeight;    // canvas height in real pixels
  uniform float uTanHalfFov;

  attribute vec4 aSeed;          // four random numbers, fixed per particle

  varying float vAlpha;
  varying float vSpark;
  varying float vMix;            // how far towards the state's second colour

  const float TAU = 6.28318530718;

  float random(float n) {
    return fract(sin(n * 91.3458) * 47453.5453);
  }

  mat3 rotateX(float a) {
    float c = cos(a), s = sin(a);
    return mat3(1.0, 0.0, 0.0,  0.0, c, s,  0.0, -s, c);
  }
  mat3 rotateY(float a) {
    float c = cos(a), s = sin(a);
    return mat3(c, 0.0, -s,  0.0, 1.0, 0.0,  s, 0.0, c);
  }
  mat3 rotateZ(float a) {
    float c = cos(a), s = sin(a);
    return mat3(c, s, 0.0,  -s, c, 0.0,  0.0, 0.0, 1.0);
  }

  // A cheap, smooth, wavy value between -1 and 1 that varies over space and time.
  float wobble(vec3 p, float t) {
    float a = sin(p.x * 2.3 + t + sin(p.y * 1.7 - t * 0.6));
    float b = sin(p.y * 2.9 - t * 1.2 + sin(p.z * 2.1 + t * 0.4));
    float c = sin(p.z * 2.6 + t * 0.8 + sin(p.x * 1.9 + t * 0.5));
    return (a + b + c) / 3.0;
  }

  // Slow loose drift, different in each direction.
  vec3 drift(vec3 p, float t) {
    return vec3(
      wobble(p.yzx, t),
      wobble(p.zxy + 2.1, t),
      wobble(p.xyz + 4.2, t)
    );
  }

  // 0: a slow breathing sphere with gently drifting particles.
  vec3 sleepingPosition(vec3 n) {
    float breathe = 0.86 + 0.055 * sin(uTime * 1.15);
    float shell = 0.94 + 0.12 * aSeed.w;
    return n * breathe * shell + drift(n * 1.6, uTime * 0.35) * 0.055;
  }

  // 1: burst outward, then snap back into a sphere with a tiny bounce.
  vec3 wakingPosition(vec3 n) {
    float t = uWakeAge / 0.2;
    float burst = t * exp(1.0 - t);                       // 0 -> 1 -> 0
    float bounce = -0.07 * sin(uWakeAge * 15.0) * exp(-uWakeAge * 4.0);
    return n * (1.0 + burst * (0.15 + 0.6 * aSeed.x) + bounce);
  }

  // 2: ripples run over the surface; louder mic means a bigger, rougher sphere.
  vec3 listeningPosition(vec3 n) {
    float wave1 = sin(dot(n, vec3(0.62, 0.74, 0.25)) * 13.0 - uTime * 7.0);
    float wave2 = sin(dot(n, vec3(-0.71, 0.18, 0.68)) * 10.0 - uTime * 5.2);
    float height = 0.01 + uMic * 0.04;
    float radius = 0.93 + uMic * 0.2 + (wave1 + wave2) * height;
    return n * radius;
  }

  // 3: three tilted orbit rings around a small core.
  vec3 thinkingPosition(vec3 n) {
    // The core: about 16% of the particles.
    if (random(aSeed.x + 3.7) < 0.16) {
      return rotateY(uSpin * 0.5) * n * (0.3 + 0.1 * aSeed.w);
    }

    float ring = floor(aSeed.x * 3.0);                    // 0, 1 or 2
    float direction = ring == 1.0 ? -1.0 : 1.0;
    // Ring speeds 1.0, 1.25, 1.5 all line up again every 4 turns, so uSpin can
    // wrap around after 4 turns (see Orb.jsx) without any visible jump.
    float angle = aSeed.y * TAU + uSpin * (1.0 + ring * 0.25) * direction;

    // Thickness: most particles stay close to the ring's centre line.
    float spreadR = (aSeed.z - 0.5) * abs(aSeed.z - 0.5) * 0.42;
    float spreadY = (aSeed.w - 0.5) * abs(aSeed.w - 0.5) * 0.30;
    float radius = 0.92 + ring * 0.16 + spreadR;

    vec3 p = vec3(cos(angle) * radius, spreadY, sin(angle) * radius);

    if (ring == 0.0) return rotateZ(0.55) * rotateX(0.35) * p;
    if (ring == 1.0) return rotateZ(-0.65) * rotateX(0.45) * p;
    return rotateZ(0.08) * rotateX(1.2) * p;
  }

  bool isStreamParticle() {
    return random(aSeed.y + 11.3) < 0.14;
  }

  // How far along its flight a stream particle is, 0..1.
  float streamProgress() {
    return fract(uTime * (0.42 + 0.22 * aSeed.y) + aSeed.z);
  }

  // 4: a calm sphere, with a stream of particles flying to the tool icon.
  vec3 toolPosition(vec3 n) {
    vec3 calm = n * (0.8 + 0.02 * sin(uTime * 2.0 + n.y * 4.0));
    if (!isStreamParticle()) return calm;

    // Fly along a curve (quadratic Bezier) from the orb to the icon.
    float t = streamProgress();
    vec3 start = normalize(mix(n, normalize(uToolTarget), 0.55)) * 0.8;
    vec3 bend = mix(start, uToolTarget, 0.5) + vec3(-0.25, 0.45, 0.2);
    vec3 end = uToolTarget + (aSeed.xzw - 0.5) * 0.12;
    vec3 p = mix(mix(start, bend, t), mix(bend, end, t), t);
    return p + (aSeed.wxy - 0.5) * 0.16 * sin(t * 3.14159);
  }

  // Rings that start at the point facing you and travel outwards, -1..1.
  float speechRipple(vec3 n) {
    float fromFront = acos(clamp(n.z, -1.0, 1.0));
    return sin(fromFront * 13.0 - uTime * 9.0);
  }

  // 5: the whole orb pulses with the speech level, and ripples run outwards.
  vec3 speakingPosition(vec3 n) {
    float surface = wobble(n * 2.2, uTime * 2.3);
    float radius = 0.93 + uSpeech * 0.15 + surface * (0.02 + uSpeech * 0.08);
    radius += speechRipple(n) * uSpeech * 0.09;
    return n * radius;
  }

  // 6: a still sphere that slowly pulses while it waits for you.
  vec3 approvalPosition(vec3 n) {
    float shell = 0.97 + 0.04 * aSeed.w;
    return n * shell * (1.0 + 0.035 * sin(uTime * 3.6));
  }

  // 7: particles scatter, then slowly re-form.
  vec3 errorPosition(vec3 n) {
    float scatter = (1.0 - exp(-uErrorAge * 10.0)) * exp(-uErrorAge * 0.95);
    vec3 outward = n * (0.97 + scatter * (0.25 + 1.1 * aSeed.y));
    vec3 chaos = (aSeed.xzw - 0.5) * scatter * 1.3;
    float jitter = 0.008 + scatter * 0.05;
    return outward + chaos + drift(n * 3.0, uTime * 3.0) * jitter;
  }

  // 8: a quicker, bigger pulse: something is ringing.
  vec3 alarmPosition(vec3 n) {
    float beat = pow(0.5 + 0.5 * sin(uTime * 7.5), 3.0);
    float shell = 0.94 + 0.08 * aSeed.w;
    return n * shell * (0.94 + 0.16 * beat);
  }

  void main() {
    // "position" is this particle's fixed spot on a unit sphere. Turn the whole
    // sphere slowly so it always looks three-dimensional.
    vec3 n = rotateY(uTime * 0.09) * position;

    // Only work out the states that are actually visible right now, and divide
    // by the weights that were used.
    vec3 p = vec3(0.0);
    float used = 0.0;
    #define ADD_STATE(i, fn) if (uWeights[i] > 0.001) { p += uWeights[i] * fn(n); used += uWeights[i]; }
    ADD_STATE(0, sleepingPosition)
    ADD_STATE(1, wakingPosition)
    ADD_STATE(2, listeningPosition)
    ADD_STATE(3, thinkingPosition)
    ADD_STATE(4, toolPosition)
    ADD_STATE(5, speakingPosition)
    ADD_STATE(6, approvalPosition)
    ADD_STATE(7, errorPosition)
    ADD_STATE(8, alarmPosition)
    p /= used;

    // Start-up and wake: the particles come in from a wide, slowly drifting cloud.
    float gathered = uBoot * uBoot * (3.0 - 2.0 * uBoot);
    if (gathered < 0.999) {
      vec3 cloud = n * (1.6 + 2.4 * aSeed.x) + (aSeed.yzw - 0.5) * 2.0 + drift(n * 2.0, uTime * 0.25) * 0.25;
      p = mix(cloud, p, gathered);
    }

    vec4 viewPosition = modelViewMatrix * vec4(p, 1.0);
    gl_Position = projectionMatrix * viewPosition;

    float size = uPointSize * (0.55 + 0.9 * aSeed.w);
    float spark = step(0.985, random(aSeed.z + 5.1));     // a few bright ones
    size *= 1.0 + spark * 0.9;
    gl_PointSize = size * uPixelHeight / (2.0 * uTanHalfFov * -viewPosition.z);

    // Particles at the back are dimmer, which gives depth.
    float depth = smoothstep(-1.1, 1.1, p.z);
    float twinkle = 0.85 + 0.15 * sin(uTime * (1.0 + aSeed.x * 2.0) + aSeed.y * TAU);
    vAlpha = mix(0.22, 0.85, depth) * twinkle;

    // Stream particles fade in as they leave and fade out as they arrive, so you
    // never see them jump from the icon back to the orb.
    if (isStreamParticle()) {
      float t = streamProgress();
      float fade = smoothstep(0.0, 0.12, t) * (1.0 - smoothstep(0.82, 1.0, t));
      vAlpha = mix(vAlpha, fade, uWeights[4]);
    }

    // Fade out towards the edges of the orb area, in an oval, so big bursts and clouds
    // never show the rectangle they are drawn in. (The tool stream flies near a corner,
    // so it only fades at the very edge.)
    vec2 screen = abs(gl_Position.xy / gl_Position.w);
    float oval = 1.0 - smoothstep(0.58, 1.02, length(screen));
    float box = 1.0 - smoothstep(0.76, 0.99, max(screen.x, screen.y));
    vAlpha *= isStreamParticle() ? mix(oval, box, uWeights[4]) : oval;
    vAlpha *= mix(0.45 + 0.55 * uWeights[1], 1.0, gathered);

    // Second colour: a swirl while thinking, ripple crests while speaking.
    float swirl = 0.5 + 0.5 * sin(atan(p.z, p.x) * 2.0 + p.y * 2.5 - uSpin * 2.0);
    float crest = smoothstep(0.35, 1.0, speechRipple(n));
    float mixed = uWeights[3] * swirl
                + uWeights[5] * clamp(uSpeech * (0.35 + 0.9 * crest), 0.0, 1.0)
                + uWeights[1] * aSeed.y
                + (uWeights[4] + uWeights[6] + uWeights[8]) * step(0.8, aSeed.x);
    vMix = clamp(mixed, 0.0, 1.0);

    vSpark = spark;

    // Fewer particles (loading screen): move the rest off screen.
    if (random(aSeed.x + 9.1) > uDensity) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
  }
`

// The fragment shader runs for each pixel of each particle: it draws a soft
// round dot. With "additive" blending, overlapping dots add up into a glow.
export const fragmentShader = /* glsl */ `
  uniform vec3 uColor;
  uniform vec3 uColor2;
  uniform float uBrightness;

  varying float vAlpha;
  varying float vSpark;
  varying float vMix;

  void main() {
    float d = length(gl_PointCoord - 0.5) * 2.0;          // 0 centre, 1 edge
    if (d > 1.0) discard;

    float soft = pow(1.0 - d, 1.5);
    vec3 color = mix(uColor, uColor2, vMix) * uBrightness;
    color = mix(color, vec3(1.0), vSpark * 0.55);

    // uColor is already an ordinary screen (sRGB) colour, so it is written out
    // as it is. Converting it again would turn orange into yellow.
    gl_FragColor = vec4(color, soft * vAlpha);
  }
`

// ---------- glow ----------
// The particles are drawn once more into a small image, blurred, and added on top.

export const glowVertexShader = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = vec4(position.xy, 0.0, 1.0);
  }
`

// A 9-sample blur in one direction (run once across, once down).
export const blurFragmentShader = /* glsl */ `
  uniform sampler2D uImage;
  uniform vec2 uStep;          // one sample's distance, in image coordinates
  varying vec2 vUv;
  void main() {
    vec3 sum = texture2D(uImage, vUv).rgb * 0.227;
    sum += (texture2D(uImage, vUv + uStep * 1.38).rgb + texture2D(uImage, vUv - uStep * 1.38).rgb) * 0.316;
    sum += (texture2D(uImage, vUv + uStep * 3.23).rgb + texture2D(uImage, vUv - uStep * 3.23).rgb) * 0.070;
    gl_FragColor = vec4(sum, 1.0);
  }
`

export const glowFragmentShader = /* glsl */ `
  uniform sampler2D uImage;
  uniform float uStrength;
  varying vec2 vUv;
  void main() {
    vec3 glow = texture2D(uImage, vUv).rgb * uStrength;
    // The canvas is see-through, so the glow needs an alpha at least as big as its colour.
    gl_FragColor = vec4(glow, clamp(max(glow.r, max(glow.g, glow.b)), 0.0, 1.0));
  }
`
