"""The feeds the News feature reads. This list is the whole configuration: to drop a source,
delete its entry (its stored stories stop being shown); to add one, add an entry.

Chosen for the subjects, not the volume: no general news outlets, no social media and no
sites whose front page follows politics. For Houston that leaves out the newspaper, the TV stations
and public radio, which carry crime and city politics. Single stories are checked in `filter.py`.
"""

from agent_system.domain.news.models import NewsSource, Topic

SOURCES: tuple[NewsSource, ...] = (
    # Science
    NewsSource(id="quanta", name="Quanta Magazine", topic=Topic.SCIENCE,
               feed_url="https://www.quantamagazine.org/feed/", homepage="https://www.quantamagazine.org"),
    NewsSource(id="sciencedaily", name="ScienceDaily", topic=Topic.SCIENCE,
               feed_url="https://www.sciencedaily.com/rss/top/science.xml", homepage="https://www.sciencedaily.com"),
    NewsSource(id="nasa", name="NASA", topic=Topic.SCIENCE,
               feed_url="https://www.nasa.gov/feed/", homepage="https://www.nasa.gov"),
    # Technology
    NewsSource(id="ieee_spectrum", name="IEEE Spectrum", topic=Topic.TECHNOLOGY,
               feed_url="https://spectrum.ieee.org/feeds/feed.rss", homepage="https://spectrum.ieee.org"),
    NewsSource(id="ars_technology_lab", name="Ars Technica: Technology Lab", topic=Topic.TECHNOLOGY,
               feed_url="https://feeds.arstechnica.com/arstechnica/technology-lab",
               homepage="https://arstechnica.com/information-technology/"),
    NewsSource(id="hackaday", name="Hackaday", topic=Topic.TECHNOLOGY,
               feed_url="https://hackaday.com/blog/feed/", homepage="https://hackaday.com"),
    # AI and machine learning
    NewsSource(id="mit_news_ai", name="MIT News: AI", topic=Topic.AI,
               feed_url="https://news.mit.edu/rss/topic/artificial-intelligence2",
               homepage="https://news.mit.edu/topic/artificial-intelligence2"),
    NewsSource(id="huggingface", name="Hugging Face Blog", topic=Topic.AI,
               feed_url="https://huggingface.co/blog/feed.xml", homepage="https://huggingface.co/blog"),
    NewsSource(id="deepmind", name="Google DeepMind", topic=Topic.AI,
               feed_url="https://deepmind.google/blog/rss.xml", homepage="https://deepmind.google/blog/"),
    # Good news
    NewsSource(id="good_news_network", name="Good News Network", topic=Topic.GOOD_NEWS,
               feed_url="https://www.goodnewsnetwork.org/feed/", homepage="https://www.goodnewsnetwork.org"),
    NewsSource(id="reasons_to_be_cheerful", name="Reasons to be Cheerful", topic=Topic.GOOD_NEWS,
               feed_url="https://reasonstobecheerful.world/feed/", homepage="https://reasonstobecheerful.world"),
    # Funny
    NewsSource(id="xkcd", name="xkcd", topic=Topic.FUNNY,
               feed_url="https://xkcd.com/atom.xml", homepage="https://xkcd.com"),
    NewsSource(id="daily_wtf", name="The Daily WTF", topic=Topic.FUNNY,
               feed_url="https://syndication.thedailywtf.com/TheDailyWtf", homepage="https://thedailywtf.com"),
    # Houston: weather, food, events, space and local business
    NewsSource(id="space_city_weather", name="Space City Weather", topic=Topic.HOUSTON,
               feed_url="https://spacecityweather.com/feed/", homepage="https://spacecityweather.com"),
    NewsSource(id="culturemap_houston", name="CultureMap Houston", topic=Topic.HOUSTON,
               feed_url="https://houston.culturemap.com/feeds/feed.rss", homepage="https://houston.culturemap.com"),
    NewsSource(id="houstonia", name="Houstonia", topic=Topic.HOUSTON,
               feed_url="https://www.houstoniamag.com/feed", homepage="https://www.houstoniamag.com"),
    NewsSource(id="houston_food_finder", name="Houston Food Finder", topic=Topic.HOUSTON,
               feed_url="https://houstonfoodfinder.com/feed/", homepage="https://houstonfoodfinder.com"),
    NewsSource(id="innovationmap_houston", name="InnovationMap Houston", topic=Topic.HOUSTON,
               feed_url="https://houston.innovationmap.com/feeds/feed.rss", homepage="https://houston.innovationmap.com"),
    NewsSource(id="nasa_johnson", name="NASA Johnson Space Center", topic=Topic.HOUSTON,
               feed_url="https://www.nasa.gov/centers-and-facilities/johnson/feed/",
               homepage="https://www.nasa.gov/johnson/"),
)

SOURCE_BY_ID: dict[str, NewsSource] = {source.id: source for source in SOURCES}
