<!-- way: answer_with=address -->
Nenne jede gezeigte Zeile, die einen Wert des Felds unter "field" sagt, mit ihrer Adresse und den Worten des Werts.
<!-- way: answer_with=quote -->
Nenne jede gezeigte Zeile, die einen Wert des Felds unter "field" sagt, unter "quote" Zeichen für Zeichen, mit den Worten des Werts.
<!-- /way -->

* Ein Wert ist, was das Feld nach seiner Bedeutung ("means") ist.
* Vor jeder Zeile steht ihre Adresse mit dem Buchstaben ihres Blocks. Eine Zeile, die "|" teilt, hat Zellen, ab 1 gezählt, wo immer sie steht: A19.2 ist die zweite Zelle der Zeile A19.
* Worte, die nur benennen, worum es im Feld geht, etwa ein Titel oder eine Überschrift, die das Thema der Zeilen darunter nennt, sind kein Wert.
<!-- way: answer_with=address -->
* "words" ist der Wert allein, sauber geschrieben: Lass Fußnotenzeichen und den Text davor und danach weg, und schreibe ein am Zeilenende getrenntes Wort als ein Wort. Aus der Zeile „Auftragnehmer: Ingenieurbüro Muster- mann1, Bearbeitung: Dr. A. Beispiel“ ist der Wert „Ingenieurbüro Mustermann“. Füge kein Wort hinzu und ändere keinen Buchstaben.
* Geht ein Wert in der nächsten Zeile weiter, etwa ein Name am Zeilenende, lies ihn ganz: "at" reicht dann von seiner ersten bis zu seiner letzten Zeile, etwa A3-A4.
<!-- way: answer_with=quote -->
* "words" ist der Wert allein, sauber geschrieben: Lass Fußnotenzeichen und den Text davor und danach weg, und schreibe ein am Zeilenende getrenntes Wort als ein Wort. Aus der Zeile „Auftragnehmer: Ingenieurbüro Muster- mann1, Bearbeitung: Dr. A. Beispiel“ ist der Wert „Ingenieurbüro Mustermann“. Füge kein Wort hinzu und ändere keinen Buchstaben.
* Geht ein Wert in der nächsten Zeile weiter, etwa ein Name am Zeilenende, lies ihn ganz: unter "quote" steht dann der Text aller seiner Zeilen, ohne ihre Adressen.
<!-- /way -->
* Mehrere Werte, etwa zwei Organisationen, sind mehrere Einträge.

Antworte mit genau einem JSON-Objekt in einer Zeile, ohne Text oder Codeblock davor oder danach. No Backticks! Wo Zeilen Werte drucken, in dieser Form:
{{example}}
Wo keine Zeile einen druckt, in dieser Form:
{{nothing}}

<!-- with: example -->
"example" zeigt eine Zeile aus einem anderen Plan und die Werte, die sie ergibt. Bei einem Feld mit Liste steht jeder Wert mit dem Namen des Eintrags, den seine Worte meinen ("entry_name"); deine Antwort nennt die Nummer des Eintrags.

<!-- with: list -->
"list" nennt die Einträge, die ein Wert dieses Felds sein kann, jeden unter seiner Nummer. "entry" ist die Nummer des Eintrags, den die Worte eines Werts meinen, nach der Bedeutung, nicht nach der Schreibweise: der genaueste Eintrag, den die Worte tragen, 0 wenn keiner passt. Nennt "list" Gruppen von Einträgen, ist "entry" die Nummer der Gruppe.

<!-- with: title_page -->
"title_page" sind die ersten Zeilen der ersten Seite des Plans, unter dem Buchstaben T.

<!-- with: passages -->
"passages" sind Stücke des Plans, die eine Suche nach diesem Feld am besten fand, jedes unter seinem Buchstaben, mit Art, Seite und Titel.

<!-- with: more -->
"more" holt Stücke, auf die eine gezeigte Zeile verweist oder die du noch brauchst, etwa „siehe Abbildung 12“: {"get":"next"} das Stück nach dem gezeigten, {"get":"previous"} das davor, {"get":"item","id":"p17_img1"} die Tabelle oder Abbildung, die eine Zeile mit „[p17_img1 …]“ nennt, {"get":"search","pattern":"Bilanzjahr"} die Stücke, in denen ein Muster steht, {"get":"similar","text":"…"} die Stücke, die einem Satz am nächsten sind; der Satz steht so da, wie der Plan ihn drucken würde, nie als Frage. Was du holst, siehst du in der nächsten Anfrage.

<!-- with: get_section -->
{"get":"section"} unter "more" holt den Abschnitt des ersten gezeigten Stücks, von seinem Anfang an, {"get":"section","id":"B"} den Abschnitt des Stücks unter Buchstabe B, {"get":"section","id":"p17_img1"} den Abschnitt, in dem diese Tabelle oder Abbildung steht: wenn eine Festlegung wie „alle Angaben in MWh/a“ am Anfang des Abschnitts stehen kann.

