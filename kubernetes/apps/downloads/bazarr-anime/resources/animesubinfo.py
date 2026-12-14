from __future__ import absolute_import
import io
import logging
import re
import zipfile
from requests import Session
from bs4 import BeautifulSoup
from subliminal_patch.subtitle import Subtitle
from subliminal_patch.providers import Provider
from subliminal_patch.subtitle import guess_matches
from subliminal.subtitle import fix_line_ending
from subliminal.utils import sanitize
from subliminal.video import Episode, Movie
from subzero.language import Language
from guessit import guessit
from .utils import FIRST_THOUSAND_OR_SO_USER_AGENTS as AGENT_LIST
from random import randint

logger = logging.getLogger(__name__)

# home-ops patch: animesub titles sequels as separate entries ("Overlord II",
# "Shingeki no Kyojin Season 3"), which upstream happily matches against any
# season. Returns the season stated in a title, or None when it states none.
_ROMAN = {'I': 1, 'II': 2, 'III': 3, 'IV': 4, 'V': 5, 'VI': 6, 'VII': 7, 'VIII': 8}


def _clean_query(title):
    """home-ops patch: animesub's search returns nothing when the query contains
    "!" ("BTOOOM! ep01", "Full Metal Panic! ep01" -> 0 hits, "BTOOOM ep01" -> hits),
    and Sonarr titles often carry it. Every search request, including the
    download-token refresh, must go through this; result titles keep the "!"."""
    return re.sub(r'\s+', ' ', re.sub(r'[!?]', ' ', title)).strip()


def _title_season(title):
    if not title:
        return None
    match = re.search(r'(?i)\b(?:season|sezon)\s*(\d{1,2})\b', title)
    if match:
        return int(match.group(1))
    match = re.search(r'(?i)\b(\d{1,2})(?:nd|rd|th|st)\s+season\b', title)
    if match:
        return int(match.group(1))
    match = re.search(r'(?i)\s(VIII|VII|VI|IV|V|III|II|I)\b(?=\s*(?:ep|odc|\d|$))', title)
    if match:
        return _ROMAN[match.group(1).upper()]
    return None


class AnimesubinfoSubtitle(Subtitle):
    """AnimeSub.info Subtitle."""
    provider_name = 'animesubinfo'

    def __init__(self, language, video, subtitle_id, title_org, title_eng, title_alt,
                 author, format_type, size, download_hash, download_count=0, description=''):
        super(AnimesubinfoSubtitle, self).__init__(language)
        self.video = video
        self.subtitle_id = subtitle_id
        self.title_org = title_org
        self.title_eng = title_eng
        self.title_alt = title_alt
        self.author = author
        self.format_type = format_type
        # home-ops patch: declare the source format so profiles with
        # originalFormat enabled keep SSA/ASS styling — upstream never sets
        # _og_format, so everything falls back to an SRT conversion.
        # Always 'ass' (never 'ssa'): libass parses both, and .ssa files
        # would get renamed to .ass by our post-processing AFTER bazarr
        # records the path — leaving DB entries pointing at missing files.
        if format_type and 'SSA' in format_type:
            self.format = 'ass'
        self.size = size
        self.download_hash = download_hash
        self.download_count = download_count
        self.description = description
        self.uploader = author  # Store author as uploader for Bazarr UI
        self.page_link = f'http://animesub.info/'
        self.release_info = f'{title_org} - {title_eng}'
        self.matches = set()

        # Parse episode and season from titles
        self.season = None
        self.episode = None
        self._parse_episode_info()

        # Parse release groups from description (Synchro field)
        self.release_groups = []
        self._parse_release_groups()

    @property
    def id(self):
        return self.subtitle_id

    def _parse_episode_info(self):
        """Parse episode and season number from subtitle titles."""
        # Pattern to match episode numbers: ep01, ep1, episode 01, etc.
        episode_pattern = r'(?:ep|episode)\s*(\d+)'
        # Pattern to match season: Season 2, S02, 2nd Season, etc.
        season_pattern = r'(?:Season|S)\s*(\d+)|(\d+)(?:nd|rd|th)\s+Season'

        # Try to extract episode from all title variants
        for title in [self.title_org, self.title_eng, self.title_alt]:
            if title and self.episode is None:
                match = re.search(episode_pattern, title, re.IGNORECASE)
                if match:
                    self.episode = int(match.group(1))
                    logger.debug(f'Parsed episode {self.episode} from title: {title}')

            if title and self.season is None:
                match = re.search(season_pattern, title, re.IGNORECASE)
                if match:
                    # Can be in group 1 (Season X, SX) or group 2 (Xnd Season)
                    self.season = int(match.group(1) or match.group(2))
                    logger.debug(f'Parsed season {self.season} from title: {title}')

    def _parse_release_groups(self):
        """Parse release groups from description (Synchro field)."""
        if not self.description:
            return

        # Look for "Synchro:" line in description
        # Examples:
        # "Synchro: [SubsPlease]"
        # "Synchro: SubsPlease, Erai-raws, VARYG (CR)"
        # "Synchro do [Erai-raws]"
        synchro_pattern = r'Synchro[:\s]+([^\n<]+)'
        match = re.search(synchro_pattern, self.description, re.IGNORECASE)

        if match:
            synchro_text = match.group(1).strip()
            logger.debug(f'Found Synchro line: {synchro_text}')

            # Extract release groups from the synchro text
            # Remove common words and extract group names
            # Patterns: [GroupName], GroupName, GroupName (source)
            groups = []

            # Pattern 1: [GroupName]
            bracket_groups = re.findall(r'\[([^\]]+)\]', synchro_text)
            groups.extend(bracket_groups)

            # Pattern 2: Clean group names separated by commas
            # Remove brackets first, then split by comma
            cleaned_text = re.sub(r'\[([^\]]+)\]', r'\1', synchro_text)
            # Remove text in parentheses like (CR)
            cleaned_text = re.sub(r'\([^)]+\)', '', cleaned_text)
            # Split by comma and clean
            parts = [p.strip() for p in cleaned_text.split(',')]
            groups.extend([p for p in parts if p and len(p) > 2])

            # Clean and deduplicate
            self.release_groups = list(set(g.strip() for g in groups if g.strip()))
            logger.debug(f'Parsed release groups: {self.release_groups}')

    def get_matches(self, video):
        logger.debug(f'Matching subtitle {self.subtitle_id} against video: {video}')

        # Sanitize titles for comparison
        video_title = sanitize(video.title if isinstance(video, Movie) else video.series)

        # Check against all three title variants
        if video_title:
            if sanitize(self.title_org) and video_title in sanitize(self.title_org):
                self.matches.add('title')
            elif sanitize(self.title_eng) and video_title in sanitize(self.title_eng):
                self.matches.add('title')
            elif sanitize(self.title_alt) and video_title in sanitize(self.title_alt):
                self.matches.add('title')

        # For episodes, check series match
        if isinstance(video, Episode):
            if video.series:
                series_sanitized = sanitize(video.series)
                if series_sanitized in (sanitize(self.title_org) or ''):
                    self.matches.add('series')
                elif series_sanitized in (sanitize(self.title_eng) or ''):
                    self.matches.add('series')
                elif series_sanitized in (sanitize(self.title_alt) or ''):
                    self.matches.add('series')

            # Episode match
            if video.episode and self.episode == video.episode:
                self.matches.add('episode')
            if video.absolute_episode and self.episode == video.absolute_episode:
                self.matches.add('episode')

            # Season match
            if video.season and self.season == video.season:
                self.matches.add('season')
            elif not self.season and 'episode' in self.matches:
                # If episode matches and no season is found, assume that season matches
                self.matches.add('season')
            else:
                pass

            # Release group match
            if self.release_groups and hasattr(video, 'release_group') and video.release_group:
                video_group = video.release_group.lower()
                for subtitle_group in self.release_groups:
                    if video_group == subtitle_group.lower():
                        self.matches.add('release_group')
                        logger.debug(f'Release group match: {video_group} == {subtitle_group}')
                        break

        # Year matching for movies
        if isinstance(video, Movie) and video.year:
            # Try to extract year from titles
            year_pattern = r'\b(19|20)\d{2}\b'
            for title in [self.title_org, self.title_eng, self.title_alt]:
                if title:
                    year_match = re.search(year_pattern, title)
                    if year_match and int(year_match.group(0)) == video.year:
                        self.matches.add('year')
                        break

        # Video type match
        video_type = 'movie' if isinstance(video, Movie) else 'episode'
        self.matches.add(video_type)

        # Format preference - Advanced SSA/ASS is better quality
        if self.format_type and 'Advanced SSA' in self.format_type:
            self.matches.add('audio_codec')  # Repurpose for format priority

        # Other properties matching from release info
        self.matches |= guess_matches(video, guessit(self.release_info, {"type": video_type}))

        logger.debug(f'Subtitle {self.subtitle_id} matches: {self.matches}')
        return self.matches


class AnimesubinfoProvider(Provider):
    """AnimeSub.info Provider."""
    languages = {Language('pol')}
    video_types = (Episode, Movie)

    base_url = 'http://animesub.info'
    search_url = 'http://animesub.info/szukaj.php'
    download_url = 'http://animesub.info/sciagnij.php'

    def __init__(self):
        self.session = None

    def initialize(self):
        self.session = Session()
        self.session.headers['User-Agent'] = AGENT_LIST[randint(0, len(AGENT_LIST) - 1)]
        # Set encoding to handle ISO-8859-2 (Polish) properly
        self.session.headers['Accept-Charset'] = 'ISO-8859-2,utf-8;q=0.7,*;q=0.3'

    def terminate(self):
        if self.session:
            self.session.close()

    def _search_titles(self, title, title_type='org'):
        """
        Search for subtitles by title.

        Args:
            title: The title to search for
            title_type: Type of title - 'org' (original), 'en' (English), 'pl' (Polish alternative)
        """
        title = _clean_query(title)
        params = {
            'szukane': title,
            'pTitle': title_type,
            'pSortuj': 'pobrn'  # Sort by download count (most popular first)
        }

        logger.debug(f'Searching AnimeSub.info for: {title} (type: {title_type})')

        try:
            response = self.session.get(self.search_url, params=params, timeout=10)
            response.raise_for_status()

            # Handle Polish encoding
            response.encoding = 'ISO-8859-2'

            return response.text
        except Exception as e:
            logger.exception(f'Error searching AnimeSub.info: {e}')
            return None

    def _parse_search_results(self, html_content, video):
        """Parse search results HTML and extract subtitle information."""
        if not html_content:
            return []

        soup = BeautifulSoup(html_content, 'html.parser')
        subtitles = []

        # Find all subtitle entries
        # Each subtitle is in a table with class "Napisy"
        subtitle_tables = soup.find_all('table', class_='Napisy', style=lambda value: value and 'text-align:center' in value)

        for table in subtitle_tables:
            try:
                rows = table.find_all('tr', class_='KNap')
                if len(rows) < 3:
                    continue

                # Extract subtitle information from the three rows
                # Row 1: Original title, date, placeholder, format
                row1 = rows[0].find_all('td')
                title_org = row1[0].get_text(strip=True) if len(row1) > 0 else ''
                date_added = row1[1].get_text(strip=True) if len(row1) > 1 else ''
                format_type = row1[3].get_text(strip=True) if len(row1) > 3 else ''

                # Row 2: English title, author, quality, size
                row2 = rows[1].find_all('td')
                title_eng = row2[0].get_text(strip=True) if len(row2) > 0 else ''

                # Parse author - try link first, then fallback to text content
                author = ''
                if len(row2) > 1:
                    author_cell = row2[1]
                    author_link = author_cell.find('a')
                    if author_link:
                        author = author_link.get_text(strip=True)
                    else:
                        author = author_cell.get_text(strip=True)
                    # Remove leading ~ if present
                    author = author.lstrip('~')

                # Parse size from the last cell of row2 (typically row2[4])
                # Note: Row2 has 5 cells due to quality bar taking 2 cells
                size = row2[-1].get_text(strip=True) if len(row2) > 0 else ''

                # Row 3: Alternative title, comments, mod, downloads
                row3 = rows[2].find_all('td')
                title_alt = row3[0].get_text(strip=True) if len(row3) > 0 else ''

                # Parse download count (format: "308 razy" or "1234 razy")
                download_count = 0
                if len(row3) > 3:
                    download_text = row3[3].get_text(strip=True)
                    try:
                        # Extract just the number from "308 razy"
                        download_count = int(download_text.split()[0])
                    except (ValueError, AttributeError, IndexError):
                        logger.debug(f'Could not parse download count from: {download_text}')
                        pass

                # Find the download form in the last row
                download_row = table.find('tr', class_='KKom')
                if not download_row:
                    continue

                form = download_row.find('form', method='POST')
                if not form:
                    continue

                # Extract subtitle ID and hash from hidden inputs
                subtitle_id_input = form.find('input', {'name': 'id'})
                hash_input = form.find('input', {'name': 'sh'})

                if not subtitle_id_input or not hash_input:
                    continue

                subtitle_id = subtitle_id_input.get('value', '')
                download_hash = hash_input.get('value', '')

                # Extract description/comment (contains Synchro info)
                description = ''
                description_cell = download_row.find('td', class_='KNap', align='left')
                if description_cell:
                    description = description_cell.get_text(strip=False)

                logger.debug(f'Found subtitle: ID={subtitle_id}, Org={title_org}, Eng={title_eng}, Alt={title_alt}, Author={author}, Downloads={download_count}')

                # Create subtitle object
                subtitle = AnimesubinfoSubtitle(
                    language=Language('pol'),
                    video=video,
                    subtitle_id=subtitle_id,
                    title_org=title_org,
                    title_eng=title_eng,
                    title_alt=title_alt,
                    author=author,
                    format_type=format_type,
                    size=size,
                    download_hash=download_hash,
                    download_count=download_count,
                    description=description
                )

                subtitles.append(subtitle)

            except Exception as e:
                logger.exception(f'Error parsing subtitle entry: {e}')
                continue

        logger.debug(f'Found {len(subtitles)} subtitles')
        return subtitles

    def list_subtitles(self, video, languages):
        """List all available subtitles for the video."""
        if Language('pol') not in languages:
            logger.debug('Polish not in requested languages')
            return []

        # Determine the search title
        if isinstance(video, Episode):
            search_title = video.series
            # For episodes, use pattern like "Kimetsu no Yaiba ep01"
            if video.absolute_episode:
                search_title_with_ep = f'{search_title} ep{video.absolute_episode}'
            elif video.episode:
                search_title_with_ep = f'{search_title} ep{video.episode:02d}'
            else:
                search_title_with_ep = None
        else:
            search_title = video.title
            search_title_with_ep = None

        all_subtitles = []

        # Try multiple search strategies
        search_strategies = []


        if isinstance(video, Episode):
            def _search_strategies_for_episode(video, search_title, search_strategies, eng=False):
                # Strategy 1: search with episode number pattern ("epXX")
                if video.episode:
                    search_title_with_ep = f'{search_title} ep{video.episode:02d}'
                    if eng:
                        search_strategies.append(('en', search_title_with_ep))
                    else:
                        search_strategies.append(('org', search_title_with_ep))
                        search_strategies.append(('pl', search_title_with_ep))

                # Strategy 2: search with absolute episode number
                # home-ops patch: animesub numbers long-runners zero-padded, and
                # its search is literal — "Naruto ep89" returns nothing while
                # "Naruto ep089" returns the entries. Try both spellings.
                if video.absolute_episode:
                    for number in dict.fromkeys((f'{video.absolute_episode}',
                                                 f'{video.absolute_episode:03d}')):
                        search_title_with_ep = f'{search_title} ep{number}'
                        if eng:
                            search_strategies.append(('en', search_title_with_ep))
                        else:
                            search_strategies.append(('org', search_title_with_ep))
                            search_strategies.append(('pl', search_title_with_ep))

                # Strategy 3: Search without episode number (for series packs or general search)
                if not any([video.episode, video.absolute_episode]):
                    if eng:
                        search_strategies.append(('en', search_title))
                    else:
                        search_strategies.append(('org', search_title))
                        search_strategies.append(('pl', search_title))

            _search_strategies_for_episode(video, video.series, search_strategies, eng=True)
            for search_title in video.alternative_series[:2]:  # Limit to first 2 alternatives
                _search_strategies_for_episode(video, search_title, search_strategies, eng=False)


        elif isinstance(video, Movie):
            def _search_strategies_for_movie(search_title, search_strategies, eng=False):
                if eng:
                    search_strategies.append(('en', search_title))
                else:
                    search_strategies.append(('org', search_title))
                    search_strategies.append(('pl', search_title))

            _search_strategies_for_movie(video.title, search_strategies, eng=True)
            for search_title in video.alternative_titles[:2]:  # Limit to first 2 alternatives
                _search_strategies_for_movie(search_title, search_strategies, eng=False)


        # Execute searches
        seen_ids = set()
        for title_type, title in search_strategies:
            html = self._search_titles(title, title_type)
            if html:
                results = self._parse_search_results(html, video)
                for sub in results:
                    if sub.subtitle_id not in seen_ids:
                        all_subtitles.append(sub)
                        seen_ids.add(sub.subtitle_id)

        # home-ops patch: upstream matches loosely — sequels ("Overlord II ep10")
        # count as a season match and the series is matched by substring, so
        # "Naruto" also hits "Boruto Naruto Next Generations". Narrow it down;
        # returning nothing beats returning another episode's subtitles.
        if isinstance(video, Episode) and all_subtitles:
            wanted_eps = {video.episode, video.absolute_episode} - {None}
            names = {sanitize(video.series) or ''}
            names |= {sanitize(t) for t in (getattr(video, 'alternative_series', None) or [])}
            names -= {''}

            def _stated_season(sub):
                return _title_season(sub.title_org) or _title_season(sub.title_eng)

            def _is_exact_title(sub):
                for title in (sub.title_org, sub.title_eng, sub.title_alt):
                    stripped = re.sub(r'(?i)\s*(?:ep|odc|episode)\s*\d+.*$', '', title or '')
                    if sanitize(stripped) in names:
                        return True
                return False

            def _right_season(sub):
                stated = _stated_season(sub)
                if stated is not None:
                    return stated == video.season
                if not video.season or video.season == 1:
                    return True
                # No season stated means season 1, unless the entry uses the
                # absolute numbering animesub gives long-running shows.
                return bool(video.absolute_episode and sub.episode == video.absolute_episode)

            kept = [s for s in all_subtitles if _right_season(s)]
            # Only trust an exact series title when one is actually on offer —
            # animesub often lists shows under their Japanese name instead.
            if any(_is_exact_title(s) for s in kept):
                kept = [s for s in kept if _is_exact_title(s)]
            # sub.episode is None for whole-season packs, which stay eligible.
            if wanted_eps:
                kept = [s for s in kept if s.episode is None or s.episode in wanted_eps]

            if len(kept) != len(all_subtitles):
                logger.debug(f'Narrowed {len(all_subtitles)} candidates down to {len(kept)} '
                             f'for {video.series} S{video.season or 0:02d}E{video.episode or 0:02d}')
            all_subtitles = kept

        logger.debug(f'Returning {len(all_subtitles)} subtitles')
        return all_subtitles

    @staticmethod
    def _pick_archive_member(subtitle, subtitle_files):
        """Pick the archive member matching the wanted episode.

        home-ops patch. Packs on animesub.info hold a whole season, so taking
        the first member gives every episode the subtitles of episode 1.
        Deliberately avoids `os` — upstream dropped that import in 1.6.1.
        """
        video = getattr(subtitle, 'video', None)
        wanted = [n for n in (getattr(video, 'episode', None),
                              getattr(video, 'absolute_episode', None),
                              getattr(subtitle, 'episode', None)) if n]
        if not wanted or len(subtitle_files) == 1:
            return subtitle_files[0]

        for name in subtitle_files:
            stem = name.replace('\\', '/').rsplit('/', 1)[-1].rsplit('.', 1)[0]
            # Drop tokens that carry digits but never an episode number
            cleaned = re.sub(
                r'(?i)\b(?:19|20)\d{2}\b|\b\d{3,4}[pi]\b|x26[45]|h\.?26[45]|'
                r'\d{1,2}\s?bit|\[[0-9a-f]{8}\]', ' ', stem)
            numbers = [int(x) for x in re.findall(r'(?i)(?:ep|odc|e)[\s._-]*(\d{1,3})', cleaned)]
            if not numbers:
                numbers = [int(x) for x in re.findall(r'(?<!\d)(\d{1,3})(?!\d)', cleaned)]
            if any(n in numbers for n in wanted):
                logger.debug(f'Archive member {name!r} matches episode {wanted[0]}')
                return name

        logger.warning(f'No archive member matches episode {wanted[0]}, '
                       f'falling back to {subtitle_files[0]!r}')
        return subtitle_files[0]

    def _refresh_download_hash(self, subtitle):
        """Fetch a currently valid 'sh' token for this subtitle.

        home-ops patch. animesub.info rotates the download token on every page
        load, and the provider runs several search strategies — so the token
        captured while parsing results is already dead by download time and the
        POST returns an HTML error page instead of subtitles. Callers must POST
        immediately after this, since any further request rotates it again.
        """
        for title in (subtitle.title_org, subtitle.title_eng, subtitle.title_alt):
            if not title:
                continue
            try:
                response = self.session.get(self.search_url,
                                            params={'szukane': _clean_query(title), 'pTitle': 'org'},
                                            timeout=10)
                response.raise_for_status()
            except Exception as e:
                logger.debug(f'Could not refresh download token via {title!r}: {e}')
                continue

            match = re.search(
                r"name=.id.\s+value=.%s.[^>]*>.{0,400}?name=.sh.\s+value=.([a-f0-9]+)."
                % re.escape(str(subtitle.subtitle_id)), response.text, re.S)
            if match:
                return match.group(1)

        logger.warning(f'No fresh download token for subtitle {subtitle.subtitle_id}, '
                       f'using the one from search (download will likely fail)')
        return None

    def download_subtitle(self, subtitle):
        """Download the subtitle content."""
        try:
            data = {
                'id': subtitle.subtitle_id,
                # home-ops patch: token must be fetched right before the POST
                'sh': self._refresh_download_hash(subtitle) or subtitle.download_hash,
                'single_file': 'Pobierz napisy'  # Submit button value
            }

            logger.debug(f'Downloading subtitle ID: {subtitle.subtitle_id}')

            response = self.session.post(self.download_url, data=data, timeout=10)
            response.raise_for_status()

            # Check if we got actual subtitle content
            if len(response.content) < 50:
                logger.debug('Downloaded file is too small, possibly an error')
                return

            # Check if it's a ZIP file
            if zipfile.is_zipfile(io.BytesIO(response.content)):
                logger.debug(f'Downloaded file is a ZIP archive, extracting...')
                with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
                    # Find subtitle files in the archive
                    subtitle_files = [f for f in zf.namelist()
                                    if f.lower().endswith(('.srt', '.ass', '.ssa', '.sub'))]

                    if not subtitle_files:
                        # home-ops patch: Polish fansubs ship TMP/mDVD subtitles as
                        # .txt (e.g. "Naruto-89-SO.txt"), which upstream skips — the
                        # download then silently returns no content at all.
                        subtitle_files = [f for f in zf.namelist()
                                          if f.lower().endswith('.txt')
                                          and 'readme' not in f.lower()
                                          and 'info' not in f.lower()]

                    if not subtitle_files:
                        logger.debug('No subtitle file found in ZIP archive')
                        return

                    # home-ops patch: upstream always took subtitle_files[0], so every
                    # episode covered by a multi-episode pack got episode 1's subtitles.
                    subtitle_file = self._pick_archive_member(subtitle, subtitle_files)
                    logger.debug(f'Extracting subtitle file: {subtitle_file}')

                    subtitle.content = fix_line_ending(zf.read(subtitle_file))
                    logger.debug(f'Successfully extracted subtitle (size: {len(subtitle.content)} bytes)')
            else:
                # Regular subtitle file
                subtitle.content = fix_line_ending(response.content)
                logger.debug(f'Successfully downloaded subtitle (size: {len(response.content)} bytes)')

        except Exception as e:
            logger.exception(f'Error downloading subtitle: {e}')
