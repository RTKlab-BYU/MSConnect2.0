# visualization_class.py
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.ticker import FuncFormatter, MaxNLocator

try:
    import chardet
except ImportError:  # UTF-8 TSVs do not need the optional detector.
    chardet = None
import config
from query_class import QueryClass


class ProteinVisualizer:
    """
    Clean visualization class for longitudinal analysis with time window filtering.
    Boxplots: optional outlier removal, species colors + markers.
    Longitudinal plot: true time axis, median abundance lines.
    """

    def __init__(self, db_path, output_dir="./visualizations", input_dir=None):
        self.db_path = db_path
        self.output_dir = output_dir
        self.input_dir = input_dir or config.INPUT_DIR
        self.query = QueryClass(db_path)

        # Style matching the example screenshot
        plt.style.use('default')
        sns.set_style("whitegrid")

        # Consistent colors (Human, Yeast, Ecoli)
        self.species_colors = {
            'Human': '#4F6BED',   # Indigo
            'Yeast': '#159D82',   # Teal
            'Ecoli': '#DD6475'    # Rose
        }
        self.species_markers = {
            'Human': 'o',   # circle
            'Yeast': 's',   # square
            'Ecoli': 'D'    # diamond
        }

        # Create output directories
        os.makedirs(self.output_dir, exist_ok=True)
        os.makedirs(os.path.join(self.output_dir, "longitudinal"), exist_ok=True)

    @staticmethod
    def _style_plot_axes(ax):
        """Apply the shared export theme locally to each chart."""
        ax.figure.set_facecolor('white')
        ax.set_facecolor('white')
        ax.set_axisbelow(True)
        ax.grid(False)
        ax.yaxis.grid(True, color='#E7EBF2', linewidth=0.8)
        for side in ('top', 'right', 'left'):
            ax.spines[side].set_visible(False)
        ax.spines['bottom'].set_color('#DCE2EC')
        ax.tick_params(axis='both', which='both', length=0, colors='#65748B',
                       labelsize=10, pad=10)
        ax.yaxis.label.set_color('#65748B')
        ax.yaxis.label.set_size(11)
        ax.yaxis.labelpad = 14

    @staticmethod
    def _plot_heading(fig, title, subtitle):
        fig.text(0.09, 0.96, title, ha='left', va='top', fontsize=19,
                 fontweight='bold', color='#17253D')
        fig.text(0.09, 0.907, subtitle, ha='left', va='top', fontsize=10,
                 color='#65748B')

    @staticmethod
    def _normalized_column_name(name):
        return ''.join(char.lower() for char in str(name) if char.isalnum())

    @staticmethod
    def _normalized_raw_run(value):
        return os.path.basename(str(value).strip().strip('"').replace('\\', '/')).lower()

    @staticmethod
    def _pair_matrix_ref(pair, role):
        sample_name = pair[f'{role}_file']
        matrix_ref = pair.get(f'{role}_matrix_run')
        if pd.isna(matrix_ref) or not str(matrix_ref).strip():
            return sample_name
        return matrix_ref

    def _find_entity_column(self, columns, entity_type):
        candidates = {
            'peptide': [
                'PEP.StrippedSequence', 'Stripped.Sequence', 'StrippedSequence',
                'Peptide.Sequence', 'Peptide', 'Sequence', 'Modified.Sequence',
                'ModifiedSequence', 'Modified.Peptide', 'PeptideSequence',
            ],
            'protein': [
                'Protein.Group', 'PG.ProteinGroups', 'PG.ProteinAccessions',
                'Protein.Accessions', 'Protein.Accession', 'Protein',
                'ProteinGroup', 'ProteinGroups', 'ProteinAccessions', 'Accession',
            ],
        }[entity_type]
        normalized_to_original = {self._normalized_column_name(col): col for col in columns}
        for candidate in candidates:
            found = normalized_to_original.get(self._normalized_column_name(candidate))
            if found is not None:
                return found
        return None

    def _get_entity_sets_by_run(self, entity_type, run_pairs):
        """Read quantified entity IDs for each run from SQLite."""
        sample_names = set(run_pairs['hyea_file']).union(run_pairs['hyeb_file'])
        return self.query.get_entity_sets_by_run(entity_type, sample_names)

    @staticmethod
    def _pair_day_label(pair):
        """Build a readable day label from the HYE A/B acquisition timestamps."""
        days = set()
        for column in ('hyea_acquisition_timestamp', 'hyeb_acquisition_timestamp'):
            value = pair.get(column)
            timestamp = pd.to_datetime(value, errors='coerce')
            if not pd.isna(timestamp):
                days.add(timestamp.date().isoformat())
        if not days:
            return 'Date not set'
        return ' / '.join(sorted(days))

    @staticmethod
    def _extract_sample_core_from_header(header):
        import re
        match = re.search(r'(HYE[_]?[AB]_[^_]+(?:_(?:blo|rep)\d+)?)', str(header), flags=re.IGNORECASE)
        return match.group(1) if match else None

    def create_entity_count_plot(self, entity_type, start_time=None, end_time=None):
        """Plot HYEA, HYEB, and shared entity counts for each paired run."""
        if entity_type not in {'peptide', 'protein'}:
            raise ValueError("entity_type must be 'peptide' or 'protein'")

        pair_df = self.query.get_run_pairs(start_time, end_time)
        if pair_df.empty:
            print(f"No run pairs found for {entity_type} counts")
            return

        pair_df['_day_label'] = pair_df.apply(self._pair_day_label, axis=1)
        pair_df['_day_sort'] = pair_df['_day_label'].where(
            pair_df['_day_label'].ne('Date not set'), '9999-99-99'
        )
        pair_df = pair_df.sort_values(
            ['_day_sort', 'concentration', 'acquisition_order', 'pair_id'],
            na_position='last',
        ).reset_index(drop=True)
        run_entities = self._get_entity_sets_by_run(entity_type, pair_df)
        if not run_entities:
            print(f"No {entity_type} abundance records found in the database")
            return

        x_values, y_values, labels, categories = [], [], [], []
        for pair_idx, pair in pair_df.iterrows():
            hyea_ref = self._pair_matrix_ref(pair, 'hyea')
            hyeb_ref = self._pair_matrix_ref(pair, 'hyeb')
            hyea_ids = run_entities.get(hyea_ref, run_entities.get(pair['hyea_file'], set()))
            hyeb_ids = run_entities.get(hyeb_ref, run_entities.get(pair['hyeb_file'], set()))
            center = pair_idx * 3 + 1
            points = [
                (center - 0.28, len(hyea_ids), 'A', 'HYEA'),
                (center, len(hyea_ids & hyeb_ids), 'Shared', 'Shared'),
                (center + 0.28, len(hyeb_ids), 'B', 'HYEB'),
            ]
            for x, y, label, category in points:
                x_values.append(x)
                y_values.append(y)
                labels.append(label)
                categories.append(category)

        colors = {'HYEA': '#4F6BED', 'Shared': '#159D82', 'HYEB': '#DD6475'}
        markers = {'HYEA': 'o', 'Shared': 'D', 'HYEB': '^'}
        fig_width = max(11.5, len(pair_df) * 2.6)
        fig, ax = plt.subplots(figsize=(fig_width, 7))
        self._style_plot_axes(ax)
        self._plot_heading(
            fig, f'{entity_type.capitalize()} counts',
            'Totals for each HYE pair · Shared counts are detected in both A and B',
        )
        # Soft panels mark each triplet without connecting independent counts.
        for pair_idx in range(len(pair_df)):
            center = pair_idx * 3 + 1
            ax.axvspan(center - 1.15, center + 1.15, color='#F4F7FC',
                       linewidth=0, zorder=0)
        for category in ['HYEA', 'Shared', 'HYEB']:
            indexes = [i for i, item in enumerate(categories) if item == category]
            ax.scatter([x_values[i] for i in indexes], [y_values[i] for i in indexes],
                       color=colors[category], marker=markers[category], s=105,
                       edgecolors='white', linewidths=1.5, label=category, zorder=3)
        for x, value in zip(x_values, y_values, strict=True):
            ax.annotate(f'{value:,}', (x, value), xytext=(0, 12),
                        textcoords='offset points', ha='center', va='bottom',
                        fontsize=10, fontweight='bold', color='#263750')
        ax.set_ylim(0, max(1, max(y_values)) * 1.18)
        ax.set_xlim(-0.4, (len(pair_df) - 1) * 3 + 2.4)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:,.0f}'))

        # Three nested label tiers: sample identity, pair number, then day.
        ax.set_xticks(x_values)
        ax.set_xticklabels(labels, rotation=0, ha='center')
        # Stagger the wider caption below A/B to keep compact triplets readable.
        for tick_label, category in zip(ax.get_xticklabels(), categories, strict=True):
            if category == 'Shared':
                tick_label.set_y(-0.055)
        for pair_idx in range(len(pair_df)):
            center = pair_idx * 3 + 1
            ax.text(
                center, -0.21, f'QC Pair {pair_idx + 1}',
                transform=ax.get_xaxis_transform(), ha='center', va='top',
                fontsize=11, fontweight='bold', color='#263750', clip_on=False,
            )

        day_groups = []
        for pair_idx, day_label in enumerate(pair_df['_day_label']):
            if day_groups and day_groups[-1][0] == day_label:
                day_groups[-1][2] = pair_idx
            else:
                day_groups.append([day_label, pair_idx, pair_idx])
        for day_label, first_pair, last_pair in day_groups:
            group_center = ((first_pair * 3) + (last_pair * 3 + 2)) / 2
            ax.plot([first_pair * 3 - 0.15, last_pair * 3 + 2.15],
                    [-0.31, -0.31], transform=ax.get_xaxis_transform(),
                    color='#DCE2EC', linewidth=1, clip_on=False)
            ax.text(
                group_center, -0.35, day_label,
                transform=ax.get_xaxis_transform(), ha='center', va='top',
                fontsize=10, color='#65748B', clip_on=False,
            )

        ax.set_xlabel('')
        ax.set_ylabel(f'{entity_type.capitalize()} total')
        ax.legend(loc='lower left', bbox_to_anchor=(0, 1.07), ncol=3,
                  frameon=False, fontsize=10, handletextpad=0.4,
                  columnspacing=1.8, borderaxespad=0, labelcolor='#65748B')
        fig.subplots_adjust(left=0.09, right=0.97, top=0.75, bottom=0.30)
        save_path = os.path.join(self.output_dir, f'{entity_type}_counts_by_pair.png')
        fig.savefig(save_path, dpi=180, bbox_inches='tight', facecolor='white')
        plt.close(fig)
        print(f"✓ {entity_type.capitalize()} count plot saved to {save_path}")
        return save_path

    def create_peptide_count_plot(self, start_time=None, end_time=None):
        return self.create_entity_count_plot('peptide', start_time, end_time)

    def create_protein_count_plot(self, start_time=None, end_time=None):
        return self.create_entity_count_plot('protein', start_time, end_time)

    # -------------------------------------------------------------------------
    #  BOXPLOTS (with outlier removal option)
    # -------------------------------------------------------------------------
    def create_all_pair_boxplots(self, start_time=None, end_time=None, remove_outliers=False,
                                 group_by='pair'):
        """
        Create boxplots grouped by HYE pair or species.
        Each box contains one pair/species distribution of log2(HYEA/HYEB).

        Parameters
        ----------
        start_time, end_time : float, optional
            Filter data by time window (e.g., minutes).
        remove_outliers : bool, default=False
            If True, outlier points are hidden; if False, they are shown with custom style.
        """
        if group_by not in {'pair', 'species'}:
            raise ValueError("group_by must be 'pair' or 'species'")
        print(f'\nCreating protein boxplots grouped by {group_by}...')
        df = self.query.get_protein_ratios(start_time, end_time)
        if df.empty:
            print("No data found in database for the given time window")
            return

        pair_order = (df[['pair_id', 'concentration', 'acquisition_order']]
                      .drop_duplicates()
                      .sort_values(['acquisition_order', 'concentration', 'pair_id'])['pair_id']
                      .tolist())
        species_order = ['Human', 'Yeast', 'Ecoli']
        group_width = 0.84
        group_count = len(species_order) if group_by == 'pair' else len(pair_order)
        box_width = group_width / group_count
        positions = []
        box_data = []
        box_species = []
        pair_centers = []

        group_order = pair_order if group_by == 'pair' else species_order
        box_pair_labels = []
        for group_idx, group in enumerate(group_order):
            center = group_idx + 1
            pair_centers.append(center)
            members = species_order if group_by == 'pair' else pair_order
            for member_idx, member in enumerate(members):
                pair_id, species = (group, member) if group_by == 'pair' else (member, group)
                pair_data = df[df['pair_id'] == pair_id]
                ratios = pd.to_numeric(
                    pair_data.loc[pair_data['species'] == species, 'ratio'], errors='coerce'
                )
                # The stored ratio is HYEB/HYEA; negate its log2 to plot HYEA/HYEB.
                values = -np.log2(ratios[ratios > 0].replace([np.inf, -np.inf], np.nan).dropna())
                if values.empty:
                    continue
                position = center + (member_idx - (len(members) - 1) / 2) * box_width
                positions.append(position)
                box_data.append(values.to_numpy())
                box_species.append(species)
                box_pair_labels.append(f'QC Pair {pair_order.index(pair_id) + 1}')

        if not box_data:
            print("No valid positive protein ratios found for boxplots")
            return

        fig_width = max(12, min(28, len(pair_order) * (0.8 if group_by == 'pair' else 1.8)))
        fig, ax = plt.subplots(figsize=(fig_width, 7))
        self._style_plot_axes(ax)
        for group_idx in range(len(group_order)):
            if group_idx % 2 == 0:
                ax.axvspan(group_idx + 0.52, group_idx + 1.48,
                           color='#F4F7FC', linewidth=0, zorder=0)
        ax.axhline(0, color='#B2BED0', linewidth=1, linestyle='--', zorder=1)
        flier_props = dict(marker='o', markerfacecolor='#7D8BA1', markersize=2.5,
                           alpha=0.25, markeredgecolor='none')
        boxplot = ax.boxplot(
            box_data,
            positions=positions,
            widths=box_width * 0.8,
            patch_artist=True,
            showfliers=not remove_outliers,
            flierprops=flier_props if not remove_outliers else None,
        )

        for patch, species in zip(boxplot['boxes'], box_species, strict=True):
            patch.set_facecolor(self.species_colors[species])
            patch.set_alpha(0.8)
            patch.set_edgecolor(self.species_colors[species])
            patch.set_linewidth(1.2)
        for median in boxplot['medians']:
            median.set_color('#17253D')
            median.set_linewidth(1.5)

        if group_by == 'pair':
            ax.set_xticks(pair_centers)
            ax.set_xticklabels([f'QC Pair {i}' for i in range(1, len(pair_order) + 1)],
                               rotation=0, ha='center')
            ax.set_xlabel('')
            title = 'Protein ratios by HYE pair'
        else:
            ax.set_xticks(positions)
            ax.set_xticklabels(box_pair_labels, rotation=45, ha='right')
            for center, species in zip(pair_centers, species_order, strict=True):
                ax.text(center, -0.18, 'E. coli' if species == 'Ecoli' else species,
                        transform=ax.get_xaxis_transform(), ha='center', va='top',
                        fontsize=11, fontweight='bold', color='#263750', clip_on=False)
            title = 'Protein ratios by species'
        ax.set_ylabel('log2(HYEA/HYEB)', fontsize=12)
        ax.set_ylim(-5, 5)
        ax.set_yticks(np.arange(-5, 6))
        self._plot_heading(fig, title,
                           'Protein log2(A / B) distributions · One box per pair and species')
        for line in boxplot['whiskers'] + boxplot['caps']:
            line.set_color('#7D8BA1')
            line.set_linewidth(1.1)
        legend_handles = [
            plt.Line2D(
                [0], [0], color=self.species_colors[species], linewidth=8,
                alpha=0.8, label='E. coli' if species == 'Ecoli' else species
            )
            for species in species_order
        ]
        ax.legend(handles=legend_handles, loc='lower left', bbox_to_anchor=(0, 1.05),
                  frameon=False, ncol=3, fontsize=10, borderaxespad=0,
                  labelcolor='#65748B')
        fig.subplots_adjust(left=0.09, right=0.97, top=0.76,
                            bottom=0.23 if group_by == 'species' else 0.12)
        filename = 'boxplot_all_pairs.png' if group_by == 'pair' else 'boxplot_by_species.png'
        save_path = os.path.join(self.output_dir, filename)
        fig.savefig(save_path, dpi=180, bbox_inches='tight', facecolor='white')
        plt.close(fig)
        print(f"✓ Created grouped boxplot for {len(pair_order)} pairs (outliers removed = {remove_outliers})")
        return save_path

    def create_species_grouped_boxplots(self, start_time=None, end_time=None,
                                       remove_outliers=False):
        """Show one box per HYE pair within each of the three species groups."""
        return self.create_all_pair_boxplots(
            start_time, end_time, remove_outliers, group_by='species'
        )

    def _create_single_boxplot(self, pair_id, pair_data, remove_outliers):
        """Create one boxplot for a specific protein pair."""
        fig, ax = plt.subplots(figsize=(10, 6))

        # Prepare data for each species
        box_data = []
        labels = []
        for species in ['Human', 'Yeast', 'Ecoli']:
            ratios = pd.to_numeric(
                pair_data[pair_data['species'] == species]['ratio'], errors='coerce'
            )
            species_vals = -np.log2(ratios[ratios > 0].replace([np.inf, -np.inf], np.nan).dropna())
            if len(species_vals) > 0:
                box_data.append(species_vals.values)
                labels.append(species)

        if not box_data:
            plt.close()
            return

        # Boxplot with optional outlier removal
        flier_props = dict(marker='o', markerfacecolor='gray', markersize=4, alpha=0.5, markeredgecolor='none')
        boxplot = ax.boxplot(box_data, labels=labels, patch_artist=True,
                             showfliers=not remove_outliers,
                             flierprops=flier_props if not remove_outliers else None)

        # Color boxes by species
        for patch, species in zip(boxplot['boxes'], labels, strict=True):
            patch.set_facecolor(self.species_colors[species])
            patch.set_alpha(0.6)
        ax.set_xticklabels(['E. coli' if species == 'Ecoli' else species for species in labels])

        # Median line styling
        for median in boxplot['medians']:
            median.set_color('#17253D')
            median.set_linewidth(2)

        # Labels and title
        ax.set_title(f'Protein Pair: {pair_id}', fontsize=14, fontweight='bold')
        ax.set_ylabel('log2(HYEA/HYEB)', fontsize=12)
        ax.set_xlabel('Species', fontsize=12)
        ax.set_ylim(-5, 5)
        ax.set_yticks(np.arange(-5, 6))
        ax.grid(True, alpha=0.3)

        # Sample size annotation
        stats_text = [f"{sp}: n={len(pair_data[pair_data['species'] == sp])}" for sp in labels]
        ax.text(0.02, 0.98, '\n'.join(stats_text), transform=ax.transAxes,
                fontsize=10, verticalalignment='top',
                bbox=dict(boxstyle='round', facecolor='white', alpha=0.8))

        plt.tight_layout()
        save_path = os.path.join(self.output_dir, f'boxplot_{pair_id}.png')
        plt.savefig(save_path, dpi=150, bbox_inches='tight')
        plt.close()

    # -------------------------------------------------------------------------
    #  LONGITUDINAL PLOT (clean, time‑aware, matches screenshot)
    # -------------------------------------------------------------------------
    def create_longitudinal_plot_like_example(self, start_time=None, end_time=None, time_col='time_min'):
        """
        Create a single longitudinal plot showing median protein abundance over time.
        Time axis uses the actual values from the database (e.g., minutes).
        Matches the style of the provided screenshot.

        Parameters
        ----------
        start_time, end_time : float, optional
            Filter data by time window.
        time_col : str, default='time_min'
            Name of the column containing numeric time values (minutes).
            If not found, falls back to 'acquisition_order'.
        """
        print("\nCreating longitudinal plot...")
        # Use raw ratio data to compute median abundance
        df = self.query.get_protein_ratios(start_time, end_time)
        if df.empty:
            print("No data found for the given time window")
            return

        # Identify time column
        if time_col not in df.columns:
            if 'acquisition_order' in df.columns:
                time_col = 'acquisition_order'
                print(f"Note: '{time_col}' used as time axis (rename if minutes needed)")
            else:
                print("No time column found (neither 'time_min' nor 'acquisition_order')")
                return

        # Convert time column to numeric just in case
        df[time_col] = pd.to_numeric(df[time_col], errors='coerce')
        df = df.dropna(subset=[time_col, 'ratio', 'species'])

        if df.empty:
            print("No valid time/ratio data after cleaning")
            return

        # Create the plot
        fig, ax = plt.subplots(figsize=(12, 7))

        for species in ['Human', 'Yeast', 'Ecoli']:
            species_df = df[df['species'] == species]
            if species_df.empty:
                continue

            # Group by time point and compute median ratio (protein abundance)
            grouped = species_df.groupby(time_col)['ratio'].median().reset_index()
            grouped = grouped.sort_values(time_col)

            # Plot median line with markers
            ax.plot(grouped[time_col], grouped['ratio'],
                    color=self.species_colors[species],
                    marker=self.species_markers[species],
                    markersize=10, linewidth=2.5,
                    label=species, markeredgecolor='black', markeredgewidth=1)

            # Optional: add number of pairs/time point as annotation
            n_pairs = len(species_df['pair_id'].unique())
            ax.text(0.02, 0.90 - 0.05*['Human','Yeast','Ecoli'].index(species),
                    f'{species}: n={n_pairs} pairs',
                    transform=ax.transAxes, fontsize=10,
                    bbox=dict(boxstyle='round', facecolor='white', alpha=0.7))

        # Styling exactly like the example
        ax.set_title('Median Protein Abundance Over Time', fontsize=16, fontweight='bold', pad=20)
        ax.set_xlabel('Time (min)' if time_col == 'time_min' else 'Time (acquisition order)', fontsize=14, fontweight='bold')
        ax.set_ylabel('Median Protein Abundance', fontsize=14, fontweight='bold')
        ax.grid(True, alpha=0.3, linestyle='--')
        ax.legend(fontsize=12, loc='upper left')

        # Use actual time points for x‑ticks (sorted unique values)
        time_points = sorted(df[time_col].unique())
        ax.set_xticks(time_points)
        # Optionally format tick labels (e.g., show one decimal if needed)
        ax.set_xticklabels([f"{t:.1f}" if t == int(t) else f"{t}" for t in time_points])

        plt.tight_layout()
        save_path = os.path.join(self.output_dir, "longitudinal", "longitudinal_median_abundance.png")
        plt.savefig(save_path, dpi=300, bbox_inches='tight')
        plt.close()
        print(f"✓ Longitudinal plot saved to {save_path}")
        return save_path

    # -------------------------------------------------------------------------
    #  CONCENTRATION COMPARISON (unchanged functionality, but uses correct colors)
    # -------------------------------------------------------------------------
    def create_concentration_comparison(self, start_time=None, end_time=None):
        """Create plots comparing different concentrations (box, bar, CV, counts)."""
        df = self.query.get_protein_ratios(start_time, end_time)
        if df.empty or 'concentration' not in df.columns:
            print("No concentration data found for the given time window")
            return

        # (The existing concentration code works well; kept as is)
        fig, axes = plt.subplots(2, 2, figsize=(14, 10))
        axes = axes.flatten()
        concentrations = sorted(df['concentration'].unique())
        x = np.arange(len(concentrations))
        width = 0.25

        # 1. Boxplots by concentration (grouped by species)
        for i, conc in enumerate(concentrations):
            conc_data = []
            labels = []
            for sp in ['Human', 'Yeast', 'Ecoli']:
                vals = df[(df['concentration'] == conc) & (df['species'] == sp)]['ratio'].dropna()
                if len(vals):
                    conc_data.append(vals.values)
                    labels.append(sp)
            if conc_data:
                bp = axes[0].boxplot(conc_data, positions=np.arange(len(labels)) + i*0.2,
                                     widths=0.15, patch_artist=True)
                for patch, sp in zip(bp['boxes'], labels, strict=True):
                    patch.set_facecolor(self.species_colors[sp])
                    patch.set_alpha(0.6)
        axes[0].set_title('Ratio Distribution by Concentration', fontsize=12, fontweight='bold')
        axes[0].set_xticks([0.1,1.1,2.1])
        axes[0].set_xticklabels(['Human','Yeast','Ecoli'])
        axes[0].grid(True, alpha=0.3, axis='y')

        # 2. Mean ratio bar plot
        mean_ratios = df.groupby(['concentration','species'])['ratio'].mean().unstack()
        for i, sp in enumerate(['Human', 'Yeast', 'Ecoli']):
            if sp in mean_ratios.columns:
                axes[1].bar(x + i*width, mean_ratios[sp].values, width,
                            label=sp, color=self.species_colors[sp], alpha=0.7)
        axes[1].set_title('Mean Ratio by Concentration', fontsize=12, fontweight='bold')
        axes[1].set_xticks(x + width)
        axes[1].set_xticklabels(concentrations)
        axes[1].legend()
        axes[1].grid(True, alpha=0.3, axis='y')

        # 3. Coefficient of Variation
        cv_data = df.groupby(['concentration','species'])['ratio'].agg(
            lambda x: (x.std()/x.mean()*100) if x.mean()!=0 else 0).unstack()
        for sp in ['Human', 'Yeast', 'Ecoli']:
            if sp in cv_data.columns:
                axes[2].plot(x, cv_data[sp].values, color=self.species_colors[sp],
                             marker=self.species_markers[sp], markersize=8, linewidth=2, label=sp)
        axes[2].set_title('Coefficient of Variation by Concentration', fontsize=12, fontweight='bold')
        axes[2].set_xticks(x)
        axes[2].set_xticklabels(concentrations)
        axes[2].grid(True, alpha=0.3)

        # 4. Number of pairs
        pair_counts = df.groupby(['concentration','species']).size().unstack()
        for i,sp in enumerate(['Human','Yeast','Ecoli']):
            if sp in pair_counts.columns:
                axes[3].bar(x + i*width, pair_counts[sp].values, width,
                            color=self.species_colors[sp], alpha=0.7, label=sp)
        axes[3].set_title('Number of Pairs by Concentration', fontsize=12, fontweight='bold')
        axes[3].set_xticks(x + width)
        axes[3].set_xticklabels(concentrations)
        axes[3].legend()
        axes[3].grid(True, alpha=0.3, axis='y')

        plt.suptitle('Concentration Analysis', fontsize=16, fontweight='bold')
        plt.tight_layout()
        save_path = os.path.join(self.output_dir, 'concentration_comparison.png')
        plt.savefig(save_path, dpi=150, bbox_inches='tight')
        plt.close()
        print("✓ Created concentration comparison plots")
        return save_path
