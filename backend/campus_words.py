"""
The words of a college in the languages of India. The language model on the institution's own server is small: it made "horse cart" of horse riding, and did not
know the Marathi word for vegetables. So for a question it gets what the words in it mean in English, and for an answer how the English ones are written.

One line for each: English | Hindi | Hindi in Latin letters | Gujarati | Marathi | Tamil | Bengali. "/" stands between words that mean the same; the first one is
written, all of them are understood, also with an ending. "-": the word is not needed there. Anybody who speaks one of these languages can add to it.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Dict, List, Tuple

LANGUAGES = ("hi", "hinglish", "gu", "mr", "ta", "bn")
_TABLE = """
fee | शुल्क/फीस/फ़ीस | fees/shulk | ફી | शुल्क/फी | கட்டணம் | ফি
fine | जुर्माना/जुर्माने | jurmana/jurmaana/fine | દંડ | दंड | அபராதம் | জরিমানা
deposit | जमा राशि/ज़मानत/जमानत | deposit/jamanat | ડિપોઝિટ | अनामत रक्कम/अनामत | வைப்புத்தொகை/முன்பணம் | জামানত
price | दाम/कीमत/क़ीमत/भाव | daam/keemat/kimat/bhaav | ભાવ/કિંમત | किंमत/भाव | விலை | দাম
rent | किराया/किराए | kiraya/kiraaya | ભાડું/ભાડા | भाडे | வாடகை | ভাড়া
discount | छूट | chhoot/chhut | છૂટ/વળતર | सूट/सवलत | தள்ளுபடி | ছাড়
free of charge | मुफ़्त/मुफ्त/निःशुल्क/नि:शुल्क | muft | મફત | मोफत/विनामूल्य | இலவசம்/இலவச | বিনামূল্যে/বিনামূল্য
certificate | प्रमाणपत्र/प्रमाण पत्र | certificate/pramanpatra | પ્રમાણપત્ર | प्रमाणपत्र | சான்றிதழ் | সার্টিফিকেট/প্রমাণপত্র
application | आवेदन | aavedan/avedan/application | અરજી | अर्ज | விண்ணப்பம்/விண்ணப்ப | আবেদন
deadline | अंतिम तिथि/आख़िरी तारीख़/आखिरी तारीख | aakhri tareekh/last date | છેલ્લી તારીખ | शेवटची तारीख/अंतिम तारीख | கடைசி தேதி | শেষ তারিখ
exam | परीक्षा | pariksha/imtihan/exam | પરીક્ષા | परीक्षा | தேர்வு | পরীক্ষা
result | परिणाम/नतीजा | parinam/natija/result | પરિણામ | निकाल | முடிவு | ফলাফল
marks | अंक | ank/marks/number | ગુણ | गुण | மதிப்பெண் | নম্বর
student | छात्र/विद्यार्थी | chhatra/chatra/student | વિદ્યાર્થી | विद्यार्थी | மாணவர் | ছাত্র/শিক্ষার্থী
teacher | शिक्षक/अध्यापक | shikshak/teacher | શિક્ષક | शिक्षक | ஆசிரியர் | শিক্ষক
staff | कर्मचारी | karmchari/staff | કર્મચારી/સ્ટાફ | कर्मचारी | ஊழியர்/பணியாளர் | কর্মী/কর্মচারী
guest | मेहमान/अतिथि | mehman/mehmaan/guest | મહેમાન | पाहुणे/पाहुणा | விருந்தினர் | অতিথি
member | सदस्य | sadasya/member | સભ્ય | सदस्य | உறுப்பினர் | সদস্য
principal | प्राचार्य/प्रधानाचार्य | pradhanacharya/principal | આચાર્ય | प्राचार्य | முதல்வர் | অধ্যক্ষ
dean's office | डीन का कार्यालय | dean office | ડીનની કચેરી | अधिष्ठाता कार्यालय | டீன் அலுவலகம் | ডিনের দপ্তর
office | कार्यालय/दफ़्तर/दफ्तर | daftar/office | કાર્યાલય/ઓફિસ | कार्यालय | அலுவலகம் | অফিস/দপ্তর
porter | दरबान/चौकीदार | chowkidar/darban | ચોકીદાર/દરવાન | द्वारपाल/पहारेकरी | வாயிற்காவலர்/காவலாளி | দারোয়ান
library | पुस्तकालय | pustakalaya/library | પુસ્તકાલય/ગ્રંથાલય | ग्रंथालय/वाचनालय | நூலகம் | গ্রন্থাগার/লাইব্রেরি
book | किताब/पुस्तक | kitab/kitaab | પુસ્તક/ચોપડી | पुस्तक | புத்தகம் | বই
hostel | छात्रावास/हॉस्टल | hostel/chhatravas | છાત્રાલય/હોસ્ટેલ | वसतिगृह | விடுதி | হোস্টেল/ছাত্রাবাস
canteen | कैंटीन/भोजनालय | canteen | કેન્ટીન | उपाहारगृह/कँटीन | உணவகம்/கேண்டீன் | ক্যান্টিন
kitchen | रसोई | rasoi/kitchen | રસોડું/રસોડા | स्वयंपाकघर | சமையலறை | রান্নাঘর
food | खाना/भोजन | khaana/khana | ખોરાક/જમવાનું | जेवण/अन्न | உணவு | খাবার
breakfast | नाश्ता/नाश्ते | nashta/naashta | નાસ્તો/નાસ્તા | न्याहारी/नाश्ता | காலை உணவு | সকালের নাস্তা/জলখাবার
lunch | दोपहर का भोजन/दोपहर का खाना | lunch/dopahar ka khana | બપોરનું ભોજન | दुपारचे जेवण | மதிய உணவு | দুপুরের খাবার
dinner | रात का खाना/रात का भोजन | dinner/raat ka khana | રાતનું ભોજન | रात्रीचे जेवण | இரவு உணவு | রাতের খাবার
vegetables | सब्ज़ी/सब्जी/सब्ज़ियाँ/सब्जियां | sabzi/sabji/sabziyan | શાકભાજી/શાક | भाजीपाला/भाज्या/भाजी | காய்கறி | শাকসবজি/সবজি
bread | डबलरोटी/ब्रेड/पाव | bread/double roti | બ્રેડ | पाव/ब्रेड | ரொட்டி | পাউরুটি/রুটি
milk | दूध | doodh/dudh | દૂધ | दूध | பால் | দুধ
egg | अंडा/अंडे | anda/ande | ઈંડું/ઈંડા | अंडे/अंडी | முட்டை | ডিম
fish | मछली | machhli/machli | માછલી | मासा/मासे | மீன் | মাছ
meat | मांस | maans/gosht | માંસ | मांस | இறைச்சி | মাংস
tea | चाय | chai | ચા | चहा | தேநீர் | চা
water | पानी | paani/pani | પાણી | पाणी | தண்ணீர்/நீர் | জল/পানি
swimming pool | तरणताल/स्विमिंग पूल | swimming pool | સ્વિમિંગ પૂલ/તરવાનો પૂલ | जलतरण तलाव | நீச்சல் குளம் | সুইমিং পুল
swimming | तैराकी/तैरने/तैरना | tairaki/tairna/tairne | સ્વિમિંગ/તરવા/તરવું | पोहणे/पोहण्या | நீச்சல் | সাঁতার
football | फुटबॉल/फ़ुटबॉल | football | ફૂટબોલ | फुटबॉल | கால்பந்து | ফুটবল
match | मैच | match | મેચ | सामना/सामने | போட்டி | ম্যাচ
player | खिलाड़ी | khiladi/khiladiyon | ખેલાડી | खेळाडू | வீரர்கள்/வீரர் | খেলোয়াড়
climbing | क्लाइंबिंग/चढ़ाई | climbing | ક્લાઇમ્બિંગ | क्लाइंबिंग/गिर्यारोहण | ஏறுதல் | ক্লাইম্বিং
sports | खेल | khel/sports | રમતગમત/રમત | खेळ/क्रीडा | விளையாட்டு | খেলাধুলা/খেলা
horse riding | घुड़सवारी/घोड़े की सवारी | ghudsawari/ghode ki sawari/ghudswari | ઘોડેસવારી | घोडेस्वारी | குதிரை சவாரி/குதிரையேற்றம் | ঘোড়ায় চড়া/অশ্বারোহণ
stable (for horses) | अस्तबल/घुड़साल | astabal/tabela | તબેલો/તબેલા | तबेला/पागा | குதிரை லாயம் | আস্তাবল
boat | नाव | naav/nav | હોડી/નાવ | होडी/नाव | படகு | নৌকা
diving | गोताखोरी | gotakhori | ડાઇવિંગ/ડૂબકી | पाणबुडी प्रशिक्षण/डायव्हिंग | டைவிங்/மூழ்குதல் | ডুব সাঁতার/ডাইভিং
bicycle | साइकिल | cycle/saikil | સાયકલ/સાઇકલ | सायकल | மிதிவண்டி/சைக்கிள் | সাইকেল
bus | बस | bus | બસ | बस | பேருந்து | বাস
trip | यात्रा/सैर | yatra/trip/tour | પ્રવાસ | सहल | பயணம்/சுற்றுலா | ভ্রমণ/সফর
gate | द्वार/गेट/फाटक | gate/phatak | દરવાજો/ગેટ | फाटक/प्रवेशद्वार | வாயில் | ফটক/গেট
key | चाबी | chaabi/chabi | ચાવી | किल्ली/चावी | சாவி | চাবি
honey | शहद | shahad/shehad | મધ | मध | தேன் | মধু
jar | मर्तबान/जार | jar/martaban | બરણી | बरणी | ஜாடி | বয়াম
flower pot | गमला/गमले | gamla/gamle | કૂંડું/કુંડું/કૂંડા/કુંડા | कुंडी/कुंड्या | பூந்தொட்டி | টব
milk | दूध | doodh/dudh | દૂધ | दूध | பால் | দুধ
egg | अंडा/अंडे | anda/ande | ઈંડું/ઈંડા/ઇંડા | अंडे/अंडी | முட்டை | ডিম
soil | मिट्टी | mitti | માટી | माती | மண் | মাটি
harvest | कटाई/फसल | katai/fasal | લણણી/પાક | कापणी/पीक | அறுவடை | ফসল
cow | गाय | gaay | ગાય | गाय | பசு | গরু
goat | बकरी | bakri | બકરી | शेळी | வெள்ளாடு | ছাগল
tree | पेड़ | ped | ઝાડ/વૃક્ષ | झाड | மரம் | গাছ
garden | बगीचा | bageecha/bagicha | બગીચો/બગીચા | बगीचा | தோட்டம் | বাগান
seed | बीज | beej | બીજ | बियाणे | விதை | বীজ
door | दरवाज़ा/दरवाजा | darwaza/darwaja | દરવાજો | दरवाजा/दार | கதவு | দরজা
window | खिड़की | khidki | બારી | खिडकी | ஜன்னல் | জানালা
clothes | कपड़े | kapde | કપડાં | कपडे | உடை/ஆடை | কাপড়/জামাকাপড়
gown | गाउन/चोगा | gown | ગાઉન | गाऊन/झगा | பட்டமளிப்பு அங்கி/அங்கி | গাউন
graduation ceremony | दीक्षांत समारोह | convocation/dikshant | પદવીદાન સમારંભ | दीक्षांत समारंभ | பட்டமளிப்பு விழா | সমাবর্তন
thesis | शोध प्रबंध/शोधप्रबंध/थीसिस | thesis | મહાનિબંધ/થીસીસ | प्रबंध | ஆய்வேடு/ஆய்வுக்கட்டுரை | থিসিস/গবেষণাপত্র
page | पृष्ठ/पन्ना/पन्ने/पेज | page/panna/panne | પાનું/પાનાં/પાના | पान/पाने/पृष्ठ | பக்கம்/பக்கங்கள் | পৃষ্ঠা/পাতা
copy | प्रति/प्रतियाँ/प्रतियां | copy/prati | નકલ | प्रत/प्रती | நகல்/பிரதி | কপি/প্রতিলিপি
printed | छपी/मुद्रित/छपा | printed/chhapi | છાપેલી/મુદ્રિત | छापील/मुद्रित | அச்சிடப்பட்ட/அச்சு | মুদ্রিত/ছাপা
drawing | चित्र/रेखाचित्र | chitra/drawing | ચિત્ર | चित्र/रेखाचित्र | வரைபடம்/ஓவியம் | অঙ্কন/আঁকা
illness | बीमारी | bimari/beemari | બીમારી/માંદગી | आजारपण/आजार | நோய் | অসুস্থতা
doctor's certificate | डॉक्टर का प्रमाणपत्र/चिकित्सा प्रमाणपत्र | medical certificate | ડૉક્ટરનું પ્રમાણપત્ર | डॉक्टरचे प्रमाणपत्र/वैद्यकीय प्रमाणपत्र | மருத்துவச் சான்றிதழ் | ডাক্তারি সার্টিফিকেট
sick room | बीमार कक्ष/चिकित्सा कक्ष | sick room | માંદગી ખંડ | आजारी कक्ष | நோயாளி அறை | অসুস্থ কক্ষ
glasses | चश्मा/चश्मे | chashma | ચશ્માં/ચશ્મા | चष्मा | மூக்குக்கண்ணாடி/கண்ணாடி | চশমা
gloves | दस्ताने | dastane | મોજાં/હાથમોજાં | हातमोजे | கையுறை | দস্তানা/গ্লাভস
helmet | हेलमेट | helmet | હેલ્મેટ | शिरस्त्राण/हेल्मेट | தலைக்கவசம் | হেলমেট
shoes | जूते | joote/jute | બૂટ/જૂતાં | बूट/पादत्राणे | காலணி | জুতা/জুতো
workshop | कार्यशाला | karyashala/workshop | કાર્યશાળા/વર્કશોપ | कार्यशाळा | பட்டறை | কর্মশালা/ওয়ার্কশপ
tool | औज़ार/औजार | auzaar/tool | સાધન/ઓજાર | अवजार/हत्यार | கருவி | যন্ত্রপাতি
machine | मशीन | machine | મશીન/યંત્ર | यंत्र/मशीन | இயந்திரம் | যন্ত্র/মেশিন
waste | कचरा/कूड़ा | kachra/kooda | કચરો | कचरा | குப்பை/கழிவு | আবর্জনা/বর্জ্য
garden | बगीचा/बाग़/बाग | bageecha/bagicha | બગીચો/બગીચા | बाग/बगीचा | தோட்டம் | বাগান
plant | पौधा/पौधे | paudha/paudhe | છોડ | रोप/रोपे/झाड | செடி/தாவரம் | গাছ/চারা
needle | सुई/सुइयाँ | sui/suiya | સોય | सुई/सुया | ஊசி | সুঁই/সুচ
sewing machine | सिलाई मशीन | silai machine/silayi machine | સિલાઈ મશીન/સીવણ મશીન | शिवणयंत्र/शिवण यंत्र/शिलाई मशीन/शिलाई यंत्र | தையல் இயந்திரம்/தையல் இயந்திர | সেলাই মেশিন
vaccination | टीका/टीके/टीकाकरण/वैक्सीन | teeka/vaccine | રસી/રસીના/રસીનો/રસીની/રસીકરણ | लस/लसीकरण/लसीचा/लसीची/लसीचे | தடுப்பூசி | টিকা
animal | जानवर/पशु | janwar/jaanvar | પ્રાણી/પશુ | प्राणी/जनावर | விலங்கு/கால்நடை | প্রাণী/পশু
music | संगीत | sangeet | સંગીત | संगीत | இசை | সঙ্গীত/গান
song | गाना/गीत | gaana/gana | ગીત | गाणे/गीत | பாடல் | গান
competition | प्रतियोगिता/मुक़ाबला | pratiyogita/competition | સ્પર્ધા/હરીફાઈ | स्पर्धा | போட்டி | প্রতিযোগিতা
team | टीम/दल | team | ટીમ/ટુકડી | संघ/गट | குழு/அணி | দল
visitor | आगंतुक/दर्शक | visitor | મુલાકાતી | भेट देणारे/अभ्यागत | பார்வையாளர் | দর্শনার্থী
ticket | टिकट | ticket | ટિકિટ | तिकीट | நுழைவுச்சீட்டு/டிக்கெட் | টিকিট
extension (more time) | समय विस्तार/मोहलत | mohlat/extension | મુદત વધારો | मुदतवाढ | கால நீட்டிப்பு | সময় বৃদ্ধি
renewal | नवीनीकरण | renewal | નવીકરણ | नूतनीकरण | புதுப்பித்தல் | নবায়ন
registration | पंजीकरण/रजिस्ट्रेशन | registration/panjikaran | નોંધણી | नोंदणी | பதிவு | নিবন্ধন
allowed | अनुमति/इजाज़त/इजाजत | allowed/ijazat/anumati | મંજૂરી/પરવાનગી | परवानगी | அனுமதி | অনুমতি
forbidden | मना/वर्जित/निषिद्ध | mana | મનાઈ | मनाई/निषिद्ध | தடை | নিষিদ্ধ/নিষেধ
compulsory | अनिवार्य/ज़रूरी/जरूरी | zaroori/zaruri/anivarya | ફરજિયાત | बंधनकारक/सक्तीचे/अनिवार्य | கட்டாயம் | বাধ্যতামূলক
opens | खुलता/खुलती/खुलते | khulta/khulti/khulte | ખુલે/ખૂલે | उघडते/उघडतो/उघडतात | திறக்கும்/திறக்கிறது | খোলে/খোলা
closes | बंद | band | બંધ | बंद | மூடப்படும்/மூடப்படுகிறது | বন্ধ
north | उत्तर | uttar | ઉત્તર | उत्तर | வடக்கு | উত্তর
south | दक्षिण | dakshin | દક્ષિણ | दक्षिण | தெற்கு | দক্ষিণ
basket | टोकरी/टोकरियाँ | tokri | ટોપલી/ટોપલા | टोपली | கூடை | ঝুড়ি
chair | कुर्सी/कुर्सियाँ/कुर्सियां | kursi/kursiyan | ખુરશી | खुर्ची/खुर्च्या | நாற்காலி | চেয়ার
table | मेज़/मेज/टेबल | mez/table | ટેબલ | टेबल | மேசை/மேஜை | টেবিল
bench | बेंच | bench | બેંચ/બેન્ચ | बाक/बेंच | பெஞ்ச் | বেঞ্চ
board | -/ब्लैकबोर्ड/बोर्ड | -/board/blackboard | -/બ્લેકબોર્ડ/બોર્ડ | -/फळा/बोर्ड | -/கரும்பலகை/பலகை | -/ব্ল্যাকবোর্ড/বোর্ড
fan | पंखा/पंखे | pankha/pankhe | પંખો/પંખા | पंखा/पंखे | மின்விசிறி | পাখা/ফ্যান
light | -/बत्ती/लाइट | -/batti/light | -/લાઇટ/બત્તી | -/लाईट/दिवा | -/விளக்கு | -/বাতি/লাইট
water tap | नल | nal | નળ | नळ | குழாய் | জলের কল
cupboard | अलमारी | almari | કબાટ | कपाट | அலமாரி | আলমারি
mattress | गद्दा/गद्दे | gadda | ગાદલું | गादी | மெத்தை | তোশক
toilet | शौचालय | shauchalay/toilet | શૌચાલય | शौचालय/स्वच्छतागृह | கழிப்பறை | শৌচাগার/টয়লেট
east | पूर्व/पूर्वी | purab/poorv | પૂર્વ | पूर्व | கிழக்கு | পূর্ব
west | पश्चिम/पश्चिमी | paschim | પશ્ચિમ | पश्चिम | மேற்கு | পশ্চিম
""".strip()
# The same for three languages that the model knows well: only words of a college that it mixes up. English | Spanish | French | German
_IN_EUROPE = """
dean's office | decanato | bureau du doyen | Dekanat
principal | director | directeur | Direktor
porter | portero/conserje | concierge/gardien | Pförtner
deposit | depósito/fianza | caution | Kaution/Pfand
fine | multa | amende | Strafe/Bußgeld
gown | toga | toge | Talar
hostel | residencia | foyer/résidence | Wohnheim
canteen | comedor/cafetería | cantine | Mensa
thesis | tesis/trabajo de fin de carrera | mémoire | Abschlussarbeit
transcript | expediente académico | relevé de notes | Notenübersicht
locker | taquilla | casier | Schließfach
certificate | certificado | certificat/attestation | Bescheinigung
extension (more time) | prórroga | prolongation | Verlängerung
tasting | degustación/cata | dégustation | Verkostung/Verkostungen
half price | mitad de precio | moitié prix | halber Preis
board | -/pizarra | -/tableau | -/Tafel
basket | cesta/canasta | panier | Korb
water tap | grifo | robinet | Wasserhahn
fan | ventilador | ventilateur | Ventilator
stable (for horses) | establo | écurie | Stall
hairnet | redecilla/cofia | charlotte/filet à cheveux | Haarnetz/Haarnetze
glasses | gafas | lunettes | Brille
sick room | enfermería | infirmerie | Krankenzimmer
archivist | archivero | archiviste | Archivar
""".strip()
EUROPE = ("es", "fr", "de")
_ALSO_ENGLISH = {"price": "costs?|prices?", "fee": "fees?|charges?", "illness": "ill|illness|sick", "opens": "opens?|is open", "closes": "closes?|closed", "allowed": "allowed|permitted", "forbidden": "forbidden|not allowed|prohibited", "staff": "staff|employees?",
                 "free of charge": "free of charge|for free|costs nothing", "stable (for horses)": "stables?", "extension (more time)": "extension", "swimming pool": "swimming pool", "swimming": "swimming|swims?", "match": "match|matches", "trip": "trips?|excursions?|tours?", "waste": "waste|rubbish|garbage",
                 "glasses": "glasses|spectacles", "compulsory": "compulsory|mandatory|obligatory|must", "registration": "registration|register", "deadline": "deadline|last day", "clothes": "clothes|clothing", "vegetables": "vegetables?", "fish": "fish", "exam": "exams?|examinations?"}
MOST = 14  # words for one text; a small model loses its way in a long list


@lru_cache(maxsize=1)
def _rows() -> List[Tuple[str, "re.Pattern[str]", Dict[str, List[str]]]]:
    rows = []
    for languages, line in [*((LANGUAGES, line) for line in _TABLE.splitlines()), *((EUROPE, line) for line in _IN_EUROPE.splitlines())]:
        english, *theirs = (part.strip() for part in line.split("|"))
        rows.append((english, re.compile(rf"\b(?:{_ALSO_ENGLISH.get(english, re.escape(english) + 's?')})\b", re.I), {of: words.split("/") for of, words in zip(languages, theirs, strict=True)}))
    return rows


@lru_cache(maxsize=1)
def _in_questions() -> Dict[str, List[Tuple["re.Pattern[str]", str, str]]]:
    """For each language what to look for. In Indian letters an ending may follow, but never something before it; a short word has to stand alone."""
    found: Dict[str, List[Tuple[re.Pattern[str], str, str]]] = {of: [] for of in (*LANGUAGES, *EUROPE)}
    for english, there, theirs in _rows():
        for of, words in theirs.items():
            for word in words:
                if of == "hinglish" and there.search(word):  # "thesis" needs no translation
                    continue
                word = word.removesuffix("ம்") if of == "ta" and len(word) > 5 else word  # கட்டணம் becomes கட்டணத்தை
                ending = r"(?![\w\u0900-\u0dff])" if of in ("hinglish", *EUROPE) or len(word) < 4 else r"[\u0900-\u0dff]{0,7}"
                if word != "-" and word.lower() != english:
                    found[of].append((re.compile(rf"(?<![\w\u0900-\u0dff]){re.escape(word)}{ending}", re.I), word, english))
    for of in found:
        found[of].sort(key=lambda one: -len(one[1]))  # "काम" never inside of a longer one that was found
    return found


def meant(question: str, language: str) -> str:
    """ "भाजीपाला = vegetables": what the words of a question mean, for the model that puts it into English."""
    left, said = question, []
    for pattern, _, english in _in_questions().get(language, ()):
        hit = pattern.search(left)
        if hit:
            said.append((question.find(hit[0]), f"{hit[0]} = {english}"))
            left = left.replace(hit[0], " ; ")
    return ", ".join(text for _, text in sorted(said)[:MOST])


def not_there(question: str, english: str, language: str) -> str:
    """ "डबलरोटी means bread": a word of the list that an English translation says in another way, "How much is a double roti?"."""
    patterns = {row[0]: row[1] for row in _rows() if language in row[2]}
    return ", ".join(f"{word} means {there}" for word, there in (one.split(" = ", 1) for one in meant(question, language).split(", ") if one) if there in patterns and not patterns[there].search(english))


def written(english: str, language: str) -> List[str]:
    """["vegetables = भाजीपाला"]: how to write the words of an English text in this language."""
    left, said = english, []
    for _, pattern, theirs in sorted((row for row in _rows() if language in row[2]), key=lambda row: -len(row[0])):  # "dean's office" before "office"
        hit = pattern.search(left)
        if hit and theirs[language][0] != "-":
            said.append((english.find(hit[0]), f"{hit[0].lower()} = {theirs[language][0]}"))
            left = pattern.sub(" ; ", left)
    return [text for _, text in sorted(said)[:MOST]]
