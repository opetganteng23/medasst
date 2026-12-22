"""Nama orang yang umum di Indonesia, untuk menyamarkan nama yang tidak ada di formulir pasien.

Daftar ini tidak lengkap. Nama yang juga kata biasa (indah, bunga, budi) aman di sini karena
hanya dicocokkan setelah sapaan atau perkenalan, atau bila ditulis dengan huruf besar di tengah kalimat."""

NAMES = frozenset("""
abdul abdullah ade adi adinda aditya agung agus ahmad aisyah ajeng akbar alfian ali alya amalia amelia amin amir
ana andi andika andre andri anggi anggraini ani anik anisa anita anton anwar ardi ardian arief arif aris arya
asep astuti atik aulia ayu bagas bambang basuki bayu benny budi budiman bunga cahya cahyono candra chandra
citra dadang damar dani daniel danu darma darmawan dede dedi deni denny desi dewa dewi dian didik dika dimas dina
dini dinda doni dwi dyah edi edy efendi eka eko elisa endah endang erna erni erwin evi fadhil fadli fahmi faisal
fajar farah farhan fatimah fauzan fauzi febri ferdi ferry fitri fitriani galih galuh gilang gita gunawan guntur
hadi hafiz haikal halimah hamzah handayani handoko hani hanif hardi hariyanto harry hartati hartono haryanto hasan
hasanah helmi hendra hendri heni henny heri herlina herman hermawan heru hidayah hidayat husein ibrahim ida ihsan
ika ikhsan ilham imam imron ina indah indra intan ira irawan irfan irma irwan ismail iwan jamal jaya joko jono
juli julianto kartika kartini kasim khadijah komang krisna kurnia kurniawan kusuma laila lestari lia lilis lina
linda lisa lukman made mahendra maman maria marlina maryam mawar maya mega melati mira muhammad mulyadi mulyani
mulyono murni nadia nana nanang nanda nining nita novi novita nugroho nur nuraini nurhayati nurul nyoman oki
okta pratama pratiwi prasetyo priyanto purnama purnomo purwanto putra putri putu rahayu rahma rahman rahmat
rahmawati ramadhan ramli rangga rani ratih ratna reni reza rian ridwan rifki riko rina rini rio riska rita rizal
rizky rizki roni rosita rudi rudy rusdi ryan safitri salim salma samsul santi santoso saputra sari sarah
satria satrio septian setiawan setyo sigit sinta siska siti slamet soleh sri subagyo sudarmono sugeng suharto
suhartini sukarno sulaiman sulastri sulistyo sumarni sumiati supri supriadi suprianto suriani surya susanti
susanto susi sutrisno suwarno suyanto syahrul syaiful taufik tedi teguh tia tina titik toni totok tri triyono tuti
udin ujang umar umi utami utomo vera vina vivi wahyu wahyudi wahyuni wahyono wati wawan wayan wibowo widodo widya
wijaya winarti windi wira wulan wulandari yanti yanto yani yanuar yati yogi yohanes yoga yudha yudi yulia yuliana
yulianti yuni yunita yusuf zahra zainal zaki zulfikar
""".split())
