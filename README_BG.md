# SBMD GCC ↔ L-Connect RGB Stack Control Center

[English README](README.md)

Windows RGB bridge, който прочита активното осветление от **Gigabyte Control
Center (GCC)** и го преобразува в избираем native ефект за **Lian Li L-Connect 3
/ L-Wireless** групите.

Проектът включва и cyberpunk Control Center за mapping на ефектите, независимо
Inner/Outer осветление по групи, startup последователност и диагностика.

> [!IMPORTANT]
> Това е независим community проект. Не е свързан, одобрен или поддържан от
> Gigabyte, Lian Li, Corsair или DeepCool.

## Основни възможности

- Автоматично следене на GCC режим, цвят, скорост и яркост.
- Настройваем mapping за Static, Pulse, Flash, Double Flash, Cycle, Rainbow и
  GCC OFF.
- При GCC OFF може да се избере blackout или отделен L-Connect ефект.
- **Merged sequence:** една native заявка за най-силен общ синхрон.
- **Parallel groups:** отделна native заявка към MAC адреса на всяка група.
- За всяка група: **Entire**, **Inner only**, **Outer only** или
  **Split Inner + Outer**.
- Независими ефекти, палитри и поддържани посоки за вътрешната и външната зона.
- Автоматично откриване на L-Wireless групите от локалните L-Connect логове.
- Подредим startup pipeline за L-Connect, GCC, iCUE, DeepCool, Armoury Crate,
  Razer, MSI Center, OpenRGB, SignalRGB и произволни приложения.
- Изцяло локална работа без cloud услуга или telemetry на проекта.
- Нормалният bridge не променя fan/PWM управлението и LCD собствеността.

## Режими за изпращане

| Режим | L-Connect заявка | Най-подходящ за | Зонов контрол |
| --- | --- | --- | --- |
| Merged sequence | Една `FanMergeLightingSetting` заявка | Максимална синхронизация между всички групи | Една обща последователност и посока |
| Parallel groups | По една `FanLightingSetting` заявка за всеки MAC | Различни ефекти за отделните групи | Entire, Inner, Outer или Split |

Parallel payload-ът е потвърден от L-Connect 3 v2.1.28 и е проверен реално както
на самостоятелен вентилатор, така и на тройни SL Wireless групи. Split режимът е
проверен с едновременни различни Inner и Outer ефекти в противоположни посоки.

## Изисквания

- Windows 10 или Windows 11.
- Python 3.11 или по-нова версия с Tkinter.
- Gigabyte Control Center с достъпен `usdata2.xml` lighting state.
- Работещ Lian Li L-Connect 3 и локалната му услуга.
- L-Wireless контролер и съвместими групи вентилатори.

Потвърдената разработваща конфигурация е L-Connect 3 v2.1.28 със SL Wireless
самостоятелни и тройни LCD групи. Други версии може също да работят, но остават
непотвърдени до реален хардуерен тест.

## Бързо стартиране

1. Изтеглете и разархивирайте последния ZIP от [Releases](https://github.com/SoulBladerMD/SBMD-GCC-LConnect-RGB-Stack-Control-Center/releases).
2. Стартирайте нормално L-Connect 3 и Gigabyte Control Center.
3. Стартирайте `30-Open-Control-Center.cmd`.
4. Отворете **L-WIRELESS** и изберете **Discover from logs**.
5. Проверете имената, броя вентилатори и MAC адресите на откритите групи.
6. В **EFFECT MATRIX** изберете `Merged sequence` или `Parallel groups`.
7. Настройте mappings и натиснете **Save + Restart Bridge**.

При първото стартиране се създават локални runtime файлове от безопасните
примери:

- `config.example.json` -> `config.json`
- `startup-config.example.json` -> `startup-config.json`

Runtime файловете са изключени от Git, защото съдържат MAC адреси и локални
пътища.

## Parallel и Split профили

В **L-WIRELESS** изберете група и натиснете **Edit RGB Profile**. Всяка група
има четири зонови режима:

- **Entire fan** — един ефект върху цялата подсветка.
- **Inner only** — ефект само върху вътрешните LED елементи.
- **Outer only** — ефект само върху външните LED елементи.
- **Split — Inner + Outer** — независими ефекти, цветове и посоки за двете зони.

Изборът на посока се активира само при ефектите, за които L-Connect предлага
такава настройка.

## Поведение при GCC OFF

При стартиране или рестартиране bridge-ът веднага прилага текущото GCC състояние.
Ако GCC е OFF и е избрано **Blackout L-Connect**, вентилаторите умишлено ще
изгаснат. Изберете **Run mapped L-Connect effect**, ако искате ефектът да
продължава и при изключено GCC осветление.

## Startup pipeline

В **BOOT PIPELINE** приложенията и bridge-ът се подреждат отгоре надолу. Всеки
елемент има:

- включване или изключване;
- път до изпълнимия файл;
- имена на процеси за readiness проверка;
- време за изчакване след стартиране;
- специализиран или общ application handler.

След запис изберете **Install login startup**. Това инсталира launcher за
текущия Windows потребител, без да променя firmware или fan curves.

## Диагностика

Основните безопасни RGB тестове са:

- `31-Test-Parallel-Blue-FIRST-GROUP-10s.cmd`
- `32-Test-Split-Meteor-LEFT-Rainbow-RIGHT-FIRST-GROUP-12s.cmd`
- `33-Test-Parallel-Blue-ALL-GROUPS-10s.cmd`

Те спират само SBMD bridge-а. L-Connect и fan/PWM контролът остават работещи.
След теста групите се възстановяват през Merged маршрута според текущото GCC
състояние. Ако GCC е OFF и е активен blackout, нормалният резултат след
възстановяването е изгасена подсветка.

Отделно именуваните MYSTIQUE/DeepCool инструменти са експериментални и се
стартират само по желание. Нормалният bridge оставя DeepCool LCD, ротацията,
sensor service и motherboard RGB sync под управлението на официалния софтуер.

## Разработка и тестове

```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONPATH = "$PWD\src"
python -m unittest discover -s tests -v
```

Създаване на чист Windows release ZIP:

```powershell
python tools/build_release.py --version 0.7.0-beta.1
```

Builder-ът никога не пакетира съществуващите `config.json` и
`startup-config.json`. В release-а се генерират чисти копия от public example
файловете.

Допълнителна информация има в [CONTRIBUTING.md](CONTRIBUTING.md),
[архитектурата](docs/ARCHITECTURE.md) и [privacy указанията](docs/PRIVACY.md).

## Подкрепа за проекта

Ако bridge-ът Ви е полезен, можете да подкрепите бъдещите хардуерни тестове,
новите mappings и развитието на интерфейса:

- [GitHub Sponsors — SoulBladerMD](https://github.com/sponsors/SoulBladerMD)
- [PayPal donation](https://www.paypal.com/cgi-bin/webscr?cmd=_s-xclick&hosted_button_id=MMDUSVMYVEV6E)

Даренията са изцяло доброволни и не променят правата, предоставени от GPL.

## Лиценз

Copyright (C) 2026 SoulBladerMD.

Проектът е лицензиран само под **GNU General Public License version 3**. Кодът
може да се използва, изучава, променя, разпространява и продава, включително като
част от готов продукт. При разпространяване на покрит binary или модифицирана
версия трябва да се запазят GPL правата и да се предостави съответният source
code под GPLv3.

Пълните условия са в [LICENSE](LICENSE), а използваните third-party notices — в
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Търговски марки

Gigabyte, Gigabyte Control Center, GCC, Lian Li, L-Connect, SL Wireless, Corsair,
iCUE и DeepCool са търговски марки на съответните им собственици. Имената се
използват единствено за описание на съвместимостта.

