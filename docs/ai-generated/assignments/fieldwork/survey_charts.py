"""Generate the two FlowMind report charts from the adjacent Excel workbook."""

from collections import Counter
from pathlib import Path
from statistics import mean, median, multimode, stdev

import matplotlib.pyplot as plt
from openpyxl import load_workbook


FOLDER = Path(__file__).resolve().parent
WORKBOOK = FOLDER / 'FlowMind_Form_Analysis.xlsx'
CHARTS = FOLDER / 'charts'


def read_answers():
    workbook = load_workbook(WORKBOOK, read_only=True, data_only=True)
    try:
        rows = workbook['Responses'].values
        headers = next(rows)
        delay_column = headers.index('Q11')
        rating_column = headers.index('Q14')
        delays = []
        ratings = []
        for number, row in enumerate(rows, start=2):
            answer = row[delay_column]
            if answer:
                factors = {item.strip() for item in answer.split(',') if item.strip()}
                if factors:
                    delays.append(factors)
            rating = row[rating_column]
            if rating is not None:
                if str(rating).strip() not in {'1', '2', '3', '4', '5'}:
                    raise ValueError(f'Check Q14 in Responses row {number}: {rating}')
                ratings.append(int(rating))
    finally:
        workbook.close()
    if not delays or not ratings:
        raise ValueError('The Responses sheet needs answers for Q11 and Q14.')
    return delays, ratings


def save_chart(labels, counts, total, filename):
    figure, axis = plt.subplots(figsize=(7.1, 2.05))
    colours = ['#146963'] + ['#43829E'] * (len(labels) - 1)
    axis.barh(labels, counts, color=colours, height=0.60)
    axis.invert_yaxis()
    axis.set_xlim(0, max(counts) * 1.42)
    axis.set_xticks([])
    axis.tick_params(axis='y', length=0, labelsize=10, pad=8)
    for spine in axis.spines.values():
        spine.set_visible(False)
    for index, count in enumerate(counts):
        label = f'{count}  ({count / total:.1%})'
        axis.text(count + 0.55, index, label, va='center', fontsize=10, color='#17364B')
    figure.tight_layout(pad=0.25)
    output = CHARTS / filename
    figure.savefig(output, dpi=220, bbox_inches='tight')
    plt.close(figure)
    print(f'Saved {output}')


def main():
    delays, ratings = read_answers()
    CHARTS.mkdir(exist_ok=True)
    short_names = {
        'Unclear task requirements': 'Unclear requirements',
        'Dependency on other team members': 'Team dependencies',
        'Sudden changes in task priorities': 'Priority changes',
    }
    frequencies = Counter(factor for answer in delays for factor in answer)
    top_five = sorted(frequencies, key=lambda factor: (-frequencies[factor], factor))[:5]
    save_chart(
        [short_names.get(factor, factor) for factor in top_five],
        [frequencies[factor] for factor in top_five],
        len(delays),
        'Q11_delay_factors.png',
    )
    distribution = Counter(ratings)
    save_chart(
        [f'Rating {score}' for score in range(1, 6)],
        [distribution[score] for score in range(1, 6)],
        len(ratings),
        'Q14_satisfaction.png',
    )
    print(f'Q11 responses: {len(delays)} | Q14 responses: {len(ratings)}')
    print(f'Mean: {mean(ratings):.2f} | Median: {median(ratings)} | Mode: {multimode(ratings)}')
    if len(ratings) > 1:
        print(f'Sample standard deviation: {stdev(ratings):.2f}')


if __name__ == '__main__':
    main()
