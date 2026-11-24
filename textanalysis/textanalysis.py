import re


def count_words(filepath, words_list):
    with open(filepath, 'r', encoding='iso-8859-1') as file:
        text = file.read().lower()
    count = 0
    for word in words_list:
        count += len(re.findall(word.lower(), text))
    return count
