"""
choice_words.py: A short name and one plain sentence for each choice of each
choice rule of the core (owner request 2026-11-27, "Bau alles wie
vorgeschlagen", point 9): the rules drawer shows the name in the select, with
the key small beside it, and the sentence of the chosen value under it. A
profile gives them for its own choice rules in its rules.py.

CHOICE_WORDS = {rule: {choice: (name, sentence)}}, applied to RULES in
docpipe/rules.py as STEPS is. The texts are English; the page finds their
German in its catalogue.

Author: Felix Vossel
"""

CHOICE_WORDS = {'decimal_mark': {',': ('Comma',
                        'A comma is the decimal mark and a point groups '
                        'thousands, as in German plans.'),
                  '.': ('Point',
                        'A point is the decimal mark and a comma groups '
                        'thousands, as in English texts.')},
 'fetch_rounds_keep': {'all': ('All rounds',
                               'Every round of fetching adds its chunks to '
                               'the request, which grows with each round.'),
                       'last': ('Last round only',
                                "A further round shows the request's own "
                                'chunks and those fetched in the round '
                                'just before, not those of earlier '
                                'rounds.')},
 'llm_provider': {'openai-compatible': ('Own server',
                                        'A server of your own that speaks '
                                        'the OpenAI protocol answers the '
                                        'requests.'),
                  'openai': ('OpenAI',
                             'The hosted OpenAI API answers the requests; '
                             'it is asked inside a reply schema and waits '
                             'when it says it is busy.'),
                  'anthropic': ('Anthropic',
                                'The hosted Anthropic API answers the '
                                'requests; it is asked inside a reply '
                                'schema and waits when it says it is '
                                'busy.'),
                  'gemini': ('Gemini',
                             'The hosted Gemini API answers the requests; '
                             'it is asked inside a reply schema and waits '
                             'when it says it is busy.')},
 'schema_grammar': {'auto': ('By kind of request',
                             'The reply schema goes out as the grammar of '
                             'the reply as each kind of request always '
                             'did: for the sentence of a search and the '
                             'second reading only on a hosted API.'),
                    'all': ('Every request',
                            'Every request that asks for JSON sends the '
                            'reply schema as the grammar of the reply.')},
 'image_format': {'png': ('PNG',
                          'A table or figure image is sent as PNG, which '
                          'keeps thin rules and small digits sharp.'),
                  'jpeg': ('JPEG',
                           'A table or figure image is sent as JPEG, which '
                           'is smaller and blurs thin rules and small '
                           'digits.')},
 'cut_off': {'hole': ('Leave a hole',
                      'A reply cut off at its limit gives nothing: the '
                      'request is split where its work can be, and where '
                      'it cannot it is a hole with its cause.'),
             'rescue': ('Keep complete entries',
                        'The complete entries of the list the reply was '
                        'cut off in are kept, the cut entry and what '
                        'followed it are not, and the request is noted as '
                        'cut off in the request log.')},
 'retry_wait_growth': {'by_cause': ('By cause',
                                    'The wait grows linearly after an '
                                    'answer that could not be read and '
                                    "doubles after the server's failure."),
                       'linear': ('Linear',
                                  'The wait grows linearly after both '
                                  'causes.'),
                       'doubling': ('Doubling',
                                    'The wait doubles after both causes.')},
 'limit_without_metrics': {'none': ('No limit',
                                    'A server that shows no load gets no '
                                    'limit, and the threads of the run '
                                    'bound the requests.'),
                           'fixed': ('Fixed limit',
                                     'A server that shows no load gets the '
                                     'limit `limit_start`, which does not '
                                     'move.')},
 'queue_order': {'oldest_document': ('Oldest document first',
                                     'The requests of the document that '
                                     'began first go first, so a document '
                                     'is finished before the next is far.'),
                 'arrival': ('In the order asked',
                             'The requests are sent in the order they were '
                             'asked.'),
                 'newest_document': ('Newest document first',
                                     'The requests of the newest document '
                                     'go first.')},
 'document_admission': {'by_server_room': ('By room on the server',
                                           'A new document is let in, one '
                                           'at a time, whenever fewer '
                                           'requests are open than the '
                                           'limit allows.'),
                        'ceiling_only': ('Up to the ceiling',
                                         'As many documents are let in as '
                                         '`documents_in_flight` allows.')},
 'schema_dialect': {'by_provider': ('As the API takes it',
                                    'The reply schema is written the way '
                                    'the hosted API takes it.'),
                    'all_required': ('All required',
                                     'Every field is required and '
                                     'nullable, which every API takes.'),
                    'optional': ('Optional', 'Fields stay optional.')},
 'show_title_page': {'always': ('Every request',
                                'Every request of the step shows the title '
                                'page.'),
                     'first': ('First request only',
                               'Only the first request of the step in a '
                               'document shows the title page.'),
                     'never': ('No request',
                               'No request of the step shows the title '
                               'page.')},
 'field_text': {'short': ('Short description',
                          'A request shows the short description the spec '
                          'gives of the field, where it has one.'),
                'whole': ('Whole description',
                          'A request shows the full description of the '
                          'field, which explains it better and takes more '
                          'room.')},
 'figure_part': {'by_field': ('By kind of field',
                              'A field of numbers reads the chunks of the '
                              "figure's numbers, any other field the chunk "
                              'of its caption.'),
                 'caption': ('Caption',
                             'Every field reads the caption of the '
                             'figure.'),
                 'numbers': ('Numbers',
                             "Every field reads the chunks of the figure's "
                             'numbers, each with the caption.')},
 'split_by': {'chunks_then_lines': ('Chunks, then lines',
                                    'A request is halved by its chunks '
                                    'first, and a single chunk by its '
                                    'lines.'),
              'lines': ('Lines only',
                        'A request is halved by the lines of each chunk '
                        'only.')},
 'search_fallback': {'field_sentence': ("Field's sentence",
                                        "The field's own search sentence "
                                        'is used, else its question, else '
                                        'its name.'),
                     'question': ('Question',
                                  'The question of the dimension is used '
                                  'as the search sentence.'),
                     'name': ('Name',
                              'The name of the dimension is used as the '
                              'search sentence.'),
                     'none': ('No sentence',
                              'No sentence is used, so the chunks keep the '
                              'order of the document.')},
 'search_finds_taken': {'first': ('First find',
                                  'Where the dimension has one value only, '
                                  'the first find of a search is taken.'),
                        'all': ('Every find',
                                'Every find of a search is taken, so a '
                                'search can make several rows.')},
 'about_other': {'passage': ('Other passage',
                             'A find counts as a find from another place '
                             'where it lies in a passage other than the '
                             "value's own."),
                 'any': ('Any chunk',
                         'Every find in a chunk the search shows is '
                         "checked, also one in the value's own passage.")},
 'about_no_reply': {'reject': ('Reject the find',
                               'Where the check whether a find is about '
                               'the value gets no answer, the find is '
                               'taken as not about the value.'),
                    'keep': ('Keep the find',
                             'Where the check gets no answer, the find is '
                             'kept.')},
 'years_in_words': {'span_ends': ('Ends of a span',
                                  'A span such as "2020 bis 2030" gives '
                                  'its first and last year, any other '
                                  'words their first year.'),
                    'first': ('First year',
                              'Always the first year the words print is '
                              'taken.')},
 'after_follow_ups': {'unbacked': ('Mark as not backed',
                                   'An answer that still does not hold '
                                   'after the follow-up requests is marked '
                                   'as not backed by its quote.'),
                      'discard': ('Leave as it was',
                                  'An answer that still does not hold '
                                  'after the follow-up requests stays as '
                                  'it was.')},
 'quote_extend_order': {'before_then_after': ('Before, then after',
                                              'A quote that is too short '
                                              'is extended with the lines '
                                              'before it first and then, '
                                              'where those are not enough, '
                                              'with the lines after it.'),
                        'after_then_before': ('After, then before',
                                              'A quote that is too short '
                                              'is extended with the lines '
                                              'after it first and then, '
                                              'where those are not enough, '
                                              'with the lines before it.')},
 'group_without_entries': {'all_entries': ('Show every entry',
                                           'Where the group a find names '
                                           'has no entry in the list, the '
                                           'whole list is shown, every '
                                           'entry with what it means.'),
                           'none': ('Choose none',
                                    'Where the group a find names has no '
                                    'entry in the list, no entry is '
                                    'chosen.')},
 'names_list_order': {'by_work': ('By work',
                                  "The names of the document's list are "
                                  'shown grouped by the work they belong '
                                  'to.'),
                      'found': ('As found',
                                "The names of the document's list are "
                                'shown in the order they were found in.')},
 'answer_leaves_out': {'words': ('Words',
                                 'The line may print more between two '
                                 'words of the answer, and inside a word '
                                 'only characters that are neither letters '
                                 'nor digits, such as a hyphen at a line '
                                 'end.'),
                       'marks': ('Marks only',
                                 'The same, and between two words the line '
                                 'prints no letter, only marks such as a '
                                 'footnote mark.'),
                       'nothing': ('Nothing',
                                   'The words of the answer stand in the '
                                   'line exactly as they are.')},
 'settled_years_taken': {'all': ('Every year',
                                 'Every year the words found for the base '
                                 'or target year name becomes that year.'),
                         'first': ('First year only',
                                   'Only the first year the words name '
                                   'becomes that year, so words such as '
                                   '"2020 and 2019" give one year.')},
 'round_ends': {'no_chunk_shown': ('No chunk shown',
                                   'A round ends after any turn in which '
                                   'no question showed a chunk of the '
                                   'supply.'),
                'supply_used_up': ('Supply used up',
                                   'A round ends only when a question '
                                   'found nothing left to show; a turn in '
                                   'which no question was reached does not '
                                   'end it.')},
 'hole_passage': {'first_passage': ('First passage',
                                    'The hole of a field asked once per '
                                    'document names the first passage of '
                                    'the document.'),
                  'last_passage': ('Last passage',
                                   'The hole of a field asked once per '
                                   'document names the last passage of the '
                                   'document.'),
                  'first_asked': ('First passage asked',
                                  'The hole of a field asked once per '
                                  'document names the first passage the '
                                  "field's first request showed.")},
 'publication_description': {'with_title': ('With the title',
                                            'The publication is described '
                                            'to the model as this '
                                            'publication together with its '
                                            'title, where a step said it, '
                                            'else as this publication '
                                            'alone.'),
                             'plain': ('Plain',
                                       'The publication is described to '
                                       'the model as this publication '
                                       'alone.')},
 'state_mode': {'by_supply': ('By the search hits',
                              'A dimension that is still open is marked '
                              'open if chunks of the search were never '
                              'shown, else as not stated in the document.'),
                'unstated': ('Not stated',
                             'A dimension that is still open is marked at '
                             'once as not stated in the document.'),
                'unanswered': ('No answer',
                               'A dimension that is still open is marked '
                               'as without an answer: a request about it '
                               'got no answer in form.'),
                'out_of_slice': ('Not asked',
                                 'A dimension that is still open is marked '
                                 'as excluded by another dimension, unless '
                                 'it already has a state.')},
 'sign_belongs': {'on': ('Sign belongs to the number',
                         'A printed sign belongs to the number: the quote '
                         '"-1.155" backs -1155, and "1.155" does not.'),
                  'off': ('Sign stays outside',
                          'The sign stays outside the number, so a quote '
                          'backs a number of either sign, and "1.155" '
                          'backs -1155 as well as 1155.')},
 'refused_keeps_quote': {'dropped': ('Drop quote and source',
                                     'A value that does not survive its '
                                     'checks loses its quote and its '
                                     'source, and its state changes from '
                                     'read to not backed.'),
                         'kept': ('Keep quote and source',
                                  'A value that does not survive its '
                                  'checks keeps the quote it was answered '
                                  'with and the source of that quote, and '
                                  'its state still says it is not '
                                  'backed.')},
 'keep_unlisted_unit': {'kept': ('Keep as printed',
                                 'A number whose unit is no entry of the '
                                 "field's list stays read with the unit as "
                                 'the document prints it, without a '
                                 'converted value, and is flagged; there '
                                 'is no other way for now.')},
 'outside_list': {'ask_again': ('Ask again',
                                'An answer to a closed list that is none '
                                'of its entries is refused with the '
                                'reason, asked again and never read.'),
                  'keep': ('Keep the wording',
                           'An answer that is none of the entries is kept '
                           'with its own wording, its entry stays empty, '
                           'and the wording is noted for the vocabulary '
                           'review.')},
 'derive_from_unit': {'ask_first_then_derive': ('Ask, then derive',
                                                'The coordinate is asked, '
                                                'and only where no answer '
                                                'is read does the spec set '
                                                'it, with the state '
                                                'derived.'),
                      'ask_only': ('Ask only',
                                   'The spec never sets the coordinate, '
                                   'and an unanswered coordinate stays '
                                   'open.')},
 'reading_wins': {'first': ('First backed answer',
                            'The first backed answer stays.'),
                  'later_backed': ('Later backed answer',
                                   'A later answer that is backed takes '
                                   'the place of the first; one that is '
                                   'not backed changes nothing.')},
 'check_accepts': {'only_refuses': ('Only refuses',
                                    'An own check of the flow adds '
                                    'refusals to the fixed checks and '
                                    'never accepts what they refuse; '
                                    'accepting it is not available.')},
 'computed_from_inputs': {'on': ('Must follow from its inputs',
                                 'A calculated number counts only where it '
                                 'follows from the numbers it names, a '
                                 'share times its whole or the sum of its '
                                 'parts, to the rounding of its printed '
                                 'places.'),
                          'off': ('Printed with inputs is enough',
                                  'A calculated number counts when the '
                                  'code printed it and its quote shows its '
                                  'inputs, whether or not the inputs make '
                                  'it.')},
 'compute_used_if_none': {'all': ('Every shown number',
                                  'Where the model names no inputs, a '
                                  'calculated row names every number the '
                                  'question showed.'),
                          'none': ('No number',
                                   'Where the model names no inputs, a '
                                   'calculated row names no number, and '
                                   'the row has no inputs to stand on.')},
 'found_stale_fallback': {'plan_in_full': ('Plan again in full',
                                           'Where the document no longer '
                                           'holds a place an earlier '
                                           'harvest found, it is planned '
                                           'from scratch as a whole.'),
                          'stop': ('Stop',
                                   'Where the document no longer holds a '
                                   'place an earlier harvest found, the '
                                   'document fails with the reason.')},
 'route_claims_by': {'quote_first': ('Quote first',
                                     'The passage that holds the quote '
                                     'gets the claim, and the label the '
                                     'model named decides only where '
                                     'several passages do.'),
                     'label_first': ('Label first',
                                     'The passage the model named gets the '
                                     'claim whenever the name is real.')},
 'trust_image_cap': {'A': ('A (no limit)',
                           'A value out of a table or figure transcribed '
                           'by a model, or out of a page transcribed '
                           'without text, can reach the best level.'),
                     'B': ('B at best',
                           'A value out of a table or figure transcribed '
                           'by a model, or out of a page transcribed '
                           'without text, has level B at best.'),
                     'C': ('C at best',
                           'A value out of a table or figure transcribed '
                           'by a model, or out of a page transcribed '
                           'without text, has level C at best.'),
                     'D': ('D at best',
                           'A value out of a table or figure transcribed '
                           'by a model, or out of a page transcribed '
                           'without text, has level D at best.')},
 'reread_order': {'stamp_key': ('By key of the stamp',
                                'The moved coordinates of a document are '
                                'read again in the alphabetical order of '
                                'their keys in the stamp.'),
                  'spec_order': ('By order of the spec',
                                 'The moved coordinates of a document are '
                                 'read again in the order of the '
                                 'parameters in the spec.')},
 'reread_refused_becomes_refusal': {'refusal': ('Becomes a refusal',
                                                'A row that no longer '
                                                'passes the checks becomes '
                                                'a refusal with its '
                                                'reason, so the graph does '
                                                'not keep the reading the '
                                                'new one was asked to '
                                                'check.'),
                                    'keep_old': ('Keep the old row',
                                                 'A row that no longer '
                                                 'passes the checks stays '
                                                 'as it was, and the '
                                                 'coordinate counts as not '
                                                 'settled.')},
 'rest_without_trace': {'skip': ('Skip the document',
                                 'A document whose earlier-read passages '
                                 'cannot be told is skipped and counted.'),
                        'read_all': ('Read all of it',
                                     'A document whose earlier-read '
                                     'passages cannot be told is read as a '
                                     'whole.')},
 'survey_fallback_order': {'document_order': ('Order of the document',
                                              'Where no ranking of the '
                                              'passages of a field was '
                                              'kept, they are read in the '
                                              'order of the document.'),
                           'reverse_document_order': ('Reverse order',
                                                      'Where no ranking of '
                                                      'the passages of a '
                                                      'field was kept, '
                                                      'they are read in '
                                                      'the reverse order '
                                                      'of the document.')},
 'remap_unlisted': {'keep_model_class': ("Keep the model's class",
                                         'A coordinate whose wording is in '
                                         'no list keeps the class the '
                                         'model chose.'),
                    'empty': ('Empty the class',
                              'The class of a coordinate whose wording is '
                              'in no list is emptied, which loses a '
                              'reading the spec did not foresee.')},
 'recheck_dropped_state': {'unanswered': ('No answer',
                                          'A dropped coordinate falls to '
                                          'the state no answer: the '
                                          'request came back without it.'),
                           'unbacked': ('Not backed',
                                        'A dropped coordinate falls to the '
                                        'state not backed: it was answered '
                                        'and the passage does not carry '
                                        'it.'),
                           'exhausted': ('Budget ended',
                                         'A dropped coordinate falls to '
                                         'the state exhausted: the budget '
                                         'ended before it was settled.')},
 'review_fields_when_no_axis': {'value_only': ('Value only',
                                               'Where the reasons of a row '
                                               'name no coordinate, the '
                                               'second reading asks only '
                                               'the value.'),
                                'all_fields': ('All fields',
                                               'Where the reasons of a row '
                                               'name no coordinate, the '
                                               'second reading asks all of '
                                               'the fields.')},
 'review_shown_passages': {'own_and_section': ('Own passage and section',
                                               'The second reading shows a '
                                               "row's own passage and the "
                                               'section above it.'),
                           'own_only': ('Own passage only',
                                        "The second reading shows a row's "
                                        'own passage alone.')},
 'sentence_fusion': {'max': ('Best score',
                             'The scores a passage gets for several search '
                             'sentences become the best of them.'),
                     'mean': ('Mean score',
                              'The scores a passage gets for several '
                              'search sentences become their mean, which '
                              'buries a good match among sentences that '
                              'have nothing to do with it.'),
                     'sum': ('Sum of scores',
                             'The scores a passage gets for several search '
                             'sentences become their sum, which favours '
                             'passages that match many sentences a '
                             'little.')},
 'search_with': {'phrase': ('Written sentence',
                            'A search goes with a sentence the model '
                            'writes as the document would print the '
                            'answer, in a request of its own.'),
                 'question': ('Question',
                              "A search goes with the dimension's own "
                              'question, with no request for a sentence.'),
                 'name': ('Name',
                          "A search goes with the dimension's name, with "
                          'no request for a sentence.')},
 'rerank_when': {'once': ('Once',
                          'The reranker orders the chunks of a search '
                          'once, when the search starts, with the search '
                          'sentence.'),
                 'each_round': ('Every round',
                                'The reranker orders the chunks also '
                                'before every further request, over the '
                                'chunks left, with the sentence of that '
                                'round; each costs one request to the '
                                'reranker.')},
 'conversation': {'none': ('Separate requests',
                           'Each question about the dimensions of one '
                           'value is a request of its own that shows the '
                           'value and the question.'),
                  'per_value': ('One conversation per value',
                                'The questions about one value go as one '
                                'conversation, each showing the earlier '
                                'questions about that value and how they '
                                'were answered.')},
 'answer_with': {'address': ('Line number',
                             'An answer names a line of the document by '
                             'the number of the line, which the request '
                             'shows.'),
                 'quote': ('Words of the line',
                           'An answer names a line by its words; an answer '
                           'whose words stand in no shown line is refused '
                           'as not in the source.')},
 'reply_order': {'address_first': ('Line first',
                                   'An answer writes the line before its '
                                   'words.'),
                 'words_first': ('Words first',
                                 'An answer writes the words of the value '
                                 'first, then the line that prints them.')},
 'example_place': {'prompt': ('In the system prompt',
                              'The example of the reply stands in the '
                              "system prompt, so the server's prefix cache "
                              'serves only the part before the example.'),
                   'message': ('In the message',
                               'The example of the reply stands at the end '
                               'of the message, so the whole system prompt '
                               'is the same for every request of a kind '
                               "and step and the server's prefix cache "
                               'serves all of it.')},
 'find_again_way': {'same': ('Same wording',
                             'The second pass of a find step asks with the '
                             'words of the first pass, so it mostly '
                             'answers the same.'),
                    'generous': ('Generous wording',
                                 'The second pass asks with a second '
                                 'wording that asks for every value the '
                                 'shown lines print, also where it is '
                                 'unsure; each value it names is checked '
                                 'like any other.')},
 'locate_match': {'partial_ratio': ('Best matching stretch',
                                    'A quote is searched as the stretch of '
                                    'the page that matches it best, '
                                    'allowing for ligatures, hyphenation '
                                    'and running heads that the extraction '
                                    'changed.')},
 'column_layout': {'auto': ('Columns where found',
                             'A page is read in columns where its text '
                             'blocks show a gap between columns, else as '
                             'one column.'),
                   'double': ('Two columns',
                              'A page is read in columns where a gap is '
                              'found, and split down the middle where '
                              'none is.'),
                   'single': ('One column',
                              'Every page is read as one column, whatever '
                              'its blocks show.')}}
