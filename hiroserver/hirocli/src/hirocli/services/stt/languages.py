"""The languages a person can say their voice messages are in: the ones Google lists for Gemini Transcribe 1 (it says
there are more), with the code OpenAI takes for each. OpenAI refuses a whole request for one code it doesn't know, so a
language outside the ones its speech models are known to hear has none.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str  # BCP-47, as Google lists it; what the preferences keep
    name: str
    iso: str = ""  # OpenAI's code; "" = its models don't take it


_ROWS = """
af-ZA|Afrikaans|af
am-ET|Amharic|am
ar-EG|Arabic (Egypt)|ar
hy-AM|Armenian|hy
rup-BG|Aromanian|
as-IN|Assamese|as
az-AZ|Azerbaijani|az
be-BY|Belarusian|be
bn-BD|Bengali (Bangladesh)|bn
bn-IN|Bengali (India)|bn
bs-BA|Bosnian|bs
bg-BG|Bulgarian|bg
my-MM|Burmese|my
yue-Hant-HK|Cantonese|yue
ca-ES|Catalan|ca
ceb|Cebuano|
cmn-Hans-CN|Chinese (Mandarin)|zh
hr-HR|Croatian|hr
cs-CZ|Czech|cs
da-DK|Danish|da
nl-NL|Dutch|nl
en-GB|English (UK)|en
en-IN|English (India)|en
en-US|English (US)|en
et-EE|Estonian|et
fil-PH|Filipino|tl
fi-FI|Finnish|fi
fr-FR|French|fr
gl-ES|Galician|gl
ka-GE|Georgian|ka
de-DE|German|de
el-GR|Greek|el
gu-IN|Gujarati|gu
ha-NG|Hausa|ha
he-IL|Hebrew|he
hi-IN|Hindi|hi
hu-HU|Hungarian|hu
is-IS|Icelandic|is
id-ID|Indonesian|id
it-IT|Italian|it
ja-JP|Japanese|ja
jv-ID|Javanese|
kea-CV|Kabuverdianu|
kn-IN|Kannada|kn
kk-KZ|Kazakh|kk
km-KH|Khmer|km
ko-KR|Korean|ko
ky-KG|Kyrgyz|
lv-LV|Latvian|lv
ln-CD|Lingala|ln
lt-LT|Lithuanian|lt
mk-MK|Macedonian|mk
ms-MY|Malay|ms
ml-IN|Malayalam|ml
mt-MT|Maltese|mt
mr-IN|Marathi|mr
mn-MN|Mongolian|mn
ne-NP|Nepali|ne
nb-NO|Norwegian|no
or-IN|Odia|
fa-IR|Persian|fa
pl-PL|Polish|pl
pt-BR|Portuguese (Brazil)|pt
pt-PT|Portuguese (Portugal)|pt
pa-IN|Punjabi|pa
ro-RO|Romanian|ro
ru-RU|Russian|ru
sr-RS|Serbian|sr
sd-Arab-IN|Sindhi|sd
sk-SK|Slovak|sk
sl-SI|Slovenian|sl
es-419|Spanish (Latin America)|es
es-US|Spanish (US)|es
sw-KE|Swahili|sw
sv-SE|Swedish|sv
tg-TJ|Tajik|tg
te-IN|Telugu|te
th-TH|Thai|th
tr-TR|Turkish|tr
uk-UA|Ukrainian|uk
uz-UZ|Uzbek|uz
vi-VN|Vietnamese|vi
"""

LANGUAGES: tuple[Language, ...] = tuple(Language(*row.split("|")) for row in _ROWS.split("\n") if row)
BY_CODE: dict[str, Language] = {lang.code: lang for lang in LANGUAGES}
