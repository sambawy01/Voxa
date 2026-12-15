"""
VOXA DPR-100 v2.3 — Canonical 6-Genre Full-Song Benchmark Prompt Suite
======================================================================
Six diverse real-world studio production archetypes spanning:
  - Tempos: 86 to 136 BPM
  - Keys: 4 Minor + 2 Major (F minor, C minor, D minor, G major, E minor, Bb major)
  - Arrangements: Full 150s multi-section vocal songs with Breakdown + Final Return
"""

GENRE_SUITE = [
    {
        "id": "g1_deep_house",
        "genre": "Melodic Deep House",
        "title": "Midnight Signal",
        "bpm": 124.0,
        "key": "F minor",
        "duration_sec": 150.0,
        "style": (
            "Modern melodic deep house and electronic soul, strict constant 124 BPM, 4/4 time, "
            "key of F minor, concert A440 tuning, repeating 4-bar chord progression Fm7 - Dbmaj7 - Bbm7 - Cm7. "
            "Tight punchy 909 four-on-the-floor kick drum, crisp clap on beats 2 and 4, clean off-beat hi-hats, "
            "warm mono-centered analog sub-bass locking to root notes, lush wide Rhodes electric piano and warm Juno synth chords, "
            "subtle muted electric guitar plucks in verse 2. Intimate soulful female lead vocal recorded close and dry with light studio plate reverb. "
            "Clear dynamic arrangement with a 4-bar intro, verse 1, pre-chorus, full chorus drop, verse 2, stripped-back drumless vocal breakdown, "
            "explosive final chorus return on exact tempo, and clean 4-bar DJ outro. Clean studio mastering, -12 LUFS, wide stereo mids, mono sub-bass, zero clipping."
        ),
        "lyrics": """[Intro]

[Verse 1]
City lights are fading through the glass tonight
Static on the wire, chasing down the quiet
Every shadow moving to the same slow pulse
Holding on to echoes till the morning comes

[Pre-Chorus]
Can you hear the frequency rise in the dark
Every single heartbeat pulling us apart

[Chorus]
Send a midnight signal across the floor
Dancing in the silence, wanting something more
Keep the rhythm steady till the night is gone
We are burning brighter in the break of dawn

[Verse 2]
Neon on the water, silver on the street
Every step is locked inside the steady beat
No more looking backward at the way we fell
Lost inside the cadence of a midnight spell

[Breakdown]
Strip away the noise, let the chords breathe slow
Wait for the horizon, watch the colors glow
Hold it in the quiet right before we fall
Three, two, one, let the rhythm call

[Chorus]
Send a midnight signal across the floor
Dancing in the silence, wanting something more
Keep the rhythm steady till the night is gone
We are burning brighter in the break of dawn

[Outro]""",
    },
    {
        "id": "g2_hiphop_rnb",
        "genre": "Boom-Bap / Neo-R&B",
        "title": "Velvet Concrete",
        "bpm": 92.0,
        "key": "C minor",
        "duration_sec": 150.0,
        "style": (
            "Modern classic boom-bap hip-hop and neo-R&B soul, strict constant 92 BPM, 4/4 time, "
            "key of C minor, concert A440 tuning, repeating 4-bar chord progression Cm9 - Abmaj7 - Fm7 - G7. "
            "Punchy dry acoustic kick drum, crisp crack snare on beats 2 and 4, clean tight hi-hats, "
            "deep warm mono-centered Moog bass guitar locking to root notes, warm Rhodes electric piano jazz voicings, "
            "subtle vinyl-clean brass swells. Smooth expressive male R&B lead vocal recorded close and dry. "
            "Structured arrangement: 4-bar Rhodes and drum intro, verse 1, smooth hook chorus, verse 2, "
            "drumless Rhodes vocal bridge breakdown, full drum return final chorus, clean 4-bar outro. "
            "Clean studio mastering, -12 LUFS, mono sub-bass, zero clipping."
        ),
        "lyrics": """[Intro]

[Verse 1]
Raindrops on the avenue, midnight turning gold
Stories in the concrete, secrets left untold
Walking through the static with a steady stride
Every heavy shadow fading to the side

[Chorus]
Velvet on the concrete, rhythm in my veins
Washing off the weight of yesterday's chains
Keep the tempo steady while the city sleeps
Promises we made are promises we keep

[Verse 2]
Corner store reflections shimmering in blue
Every single bar is bringing back the truth
Subway humming low beneath the avenue lights
Turning all the quiet into brighter nights

[Breakdown]
Drop the drums away and let the chords remain
Breathing through the silence after heavy rain
Wait until the pocket calls us back again
Counting down the measure right before the spin

[Chorus]
Velvet on the concrete, rhythm in my veins
Washing off the weight of yesterday's chains
Keep the tempo steady while the city sleeps
Promises we made are promises we keep

[Outro]""",
    },
    {
        "id": "g3_afro_arabic",
        "genre": "Afro-House / Arabic Oud",
        "title": "Cairo Horizon",
        "bpm": 118.0,
        "key": "D minor",
        "duration_sec": 150.0,
        "style": (
            "Organic Afro-House and Cairo Arabic fusion, strict constant 118 BPM, 4/4 time, "
            "key of D minor, concert A440 tuning, repeating 4-bar progression Dm - Bb - Gm7 - A7. "
            "Warm punchy four-on-the-floor kick drum, crisp wooden shakers, authentic Egyptian Darbuka percussion groove, "
            "deep mono-centered log-drum and analog sub-bass, close-miked cedar acoustic Arabic Oud melodic riffs, "
            "warm nocturnal string pad. Expressive warm female vocal in English recorded clean and dry. "
            "Full dynamic arrangement: 4-bar percussion and oud intro, verse 1, hypnotic chorus, verse 2, "
            "drumless solo Oud and vocal breakdown, explosive full percussion final chorus drop, clean 4-bar DJ outro. "
            "Clean studio mastering, -12 LUFS, mono sub-bass, zero clipping."
        ),
        "lyrics": """[Intro]

[Verse 1]
Golden desert wind across the river stone
Calling through the night until we find our own
Strings of cedar wood begin to softly play
Guiding every footstep till the break of day

[Chorus]
Meet me on the Cairo horizon tonight
Moving with the pulse beneath the amber light
Drums upon the sand are keeping us alive
Underneath the stars our spirits come alive

[Verse 2]
Lanterns on the water glowing warm and deep
Rhythms in the courtyard never go to sleep
Echoes of the ancient melody remain
Dancing through the fire, washing out the pain

[Breakdown]
Quiet all the drums and let the Oud sing clear
Every single note is pulling heaven near
Hold the breath of night before the thunder calls
Feel the golden pulse before the rhythm falls

[Chorus]
Meet me on the Cairo horizon tonight
Moving with the pulse beneath the amber light
Drums upon the sand are keeping us alive
Underneath the stars our spirits come alive

[Outro]""",
    },
    {
        "id": "g4_acoustic_pop",
        "genre": "Acoustic Pop / Piano",
        "title": "Paper Lanterns",
        "bpm": 86.0,
        "key": "G major",
        "duration_sec": 150.0,
        "style": (
            "Modern acoustic pop and warm piano ballad, strict constant 86 BPM, 4/4 time, "
            "key of G major, concert A440 tuning, repeating 4-bar chord progression G - D - Em7 - Cmaj7. "
            "Warm close-miked grand piano, crisp fingerpicked steel-string acoustic guitar, tight natural studio drum kit, "
            "warm mono-centered electric bass guitar, gentle string quartet harmonies in the chorus. "
            "Clear intimate female pop lead vocal with dry studio presence. "
            "Structured arrangement: 4-bar piano intro, verse 1, uplifting chorus, verse 2, "
            "stripped-back piano and vocal breakdown bridge, full band final chorus lift, clean 4-bar piano outro. "
            "Clean studio mastering, -13 LUFS, zero clipping."
        ),
        "lyrics": """[Intro]

[Verse 1]
Morning through the window painted soft and wide
Pages on the table we left open by our side
Every quiet word is hanging in the air
Tracing out the footsteps leading everywhere

[Chorus]
Lift the paper lanterns up into the sky
Watch the golden embers slowly drift on by
Even when the road is bending out of sight
We can carry warmth into the darkest night

[Verse 2]
Photographs of summer leaning on the shelf
Finding every piece we promised to ourselves
Melodies of rain against the wooden roof
Every gentle chord is shining like the truth

[Breakdown]
Let the drums fall silent, only piano stays
Holding every memory of those brighter days
Breathe into the quiet right before we soar
Open up the doorway into something more

[Chorus]
Lift the paper lanterns up into the sky
Watch the golden embers slowly drift on by
Even when the road is bending out of sight
We can carry warmth into the darkest night

[Outro]""",
    },
    {
        "id": "g5_indie_rock",
        "genre": "Indie Rock / Live Band",
        "title": "Neon Static",
        "bpm": 136.0,
        "key": "E minor",
        "duration_sec": 150.0,
        "style": (
            "Modern energetic indie rock and alternative band production, strict constant 136 BPM, 4/4 time, "
            "key of E minor, concert A440 tuning, repeating 4-bar chord progression Em - C - G - D. "
            "Tight punchy live studio drum kit with crisp snare and driving eighth-note hi-hats, "
            "picked Fender Precision electric bass centered in mono, clean stereo-panned crunch electric rhythm guitars, "
            "bright shimmering lead guitar hook. Energetic clear male indie rock vocal recorded dry and upfront. "
            "Structured arrangement: 4-bar drum and guitar intro, verse 1, anthemic chorus, verse 2, "
            "half-time clean guitar and vocal breakdown bridge, explosive full-band final chorus return, tight 4-bar ending. "
            "Clean studio rock mastering, -11 LUFS, zero clipping."
        ),
        "lyrics": """[Intro]

[Verse 1]
Turn the amplifier up against the wall
Running down the hallway before the curtains fall
Sparks along the wire singing loud and bright
Chasing every skyline through the city night

[Chorus]
We are neon static cutting through the gray
Driving down the highway till the break of day
Nothing left to hold us when the guitars roar
Standing on the edge and shouting out for more

[Verse 2]
Sneakers on the pavement beating out the time
Every broken signal turning into rhyme
Headlights in the mirror fading out of view
Every single chord is ringing clear and true

[Breakdown]
Pull the cymbals back and let the clean chords ring
Silence in the room before the voices sing
Hold the tension steady till the snare drum hits
Ready for the spark to light the night to bits

[Chorus]
We are neon static cutting through the gray
Driving down the highway till the break of day
Nothing left to hold us when the guitars roar
Standing on the edge and shouting out for more

[Outro]""",
    },
    {
        "id": "g6_funk_neosoul",
        "genre": "Funk / Neo-Soul Groove",
        "title": "Golden Pocket",
        "bpm": 106.0,
        "key": "Bb major",
        "duration_sec": 150.0,
        "style": (
            "Crisp modern funk and neo-soul band groove, strict constant 106 BPM, 4/4 time, "
            "key of Bb major, concert A440 tuning, repeating 4-bar chord progression Bbmaj7 - Gm7 - Cm9 - F7. "
            "Tight dry dead-snare funk drum kit with crisp ghost notes and tight hi-hats, "
            "punchy mono-centered fingerstyle electric bass groove, funky muted clean Stratocaster rhythm guitar, "
            "warm Wurlitzer electric piano chords and tight brass stabs. Soulful groovy female lead vocal recorded close and dry. "
            "Structured arrangement: 4-bar bass and drum pocket intro, verse 1, infectious chorus, verse 2, "
            "stripped-back bass and vocal breakdown, full band brass final chorus return, clean 4-bar groove outro. "
            "Clean studio mastering, -12 LUFS, mono low-end, zero clipping."
        ),
        "lyrics": """[Intro]

[Verse 1]
Step into the groove and let your shoulders drop
Every syncopated beat is never gonna stop
Sunlight on the vinyl spinning smooth and clean
Living in the brightest pocket ever seen

[Chorus]
Stay inside the golden pocket all night long
Feel the bassline lifting up a brand new song
Hands up in the rhythm, moving left to right
Keeping every measure glowing warm and bright

[Verse 2]
Horns upon the corner hitting right on cue
Every funky chord is painting gold on blue
Dancing on the floor without a single care
Magic in the tempo floating through the air

[Breakdown]
Strip away the horns and leave the bass alone
Feel the steady pulse inside the groove we own
Clap it on the two and hold it on the four
Wait until the band comes rushing through the door

[Chorus]
Stay inside the golden pocket all night long
Feel the bassline lifting up a brand new song
Hands up in the rhythm, moving left to right
Keeping every measure glowing warm and bright

[Outro]""",
    },
]
