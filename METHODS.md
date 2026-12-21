# Model and inference

The question is how the same idealised source appears at near-surface detectors in three different material models. The comparisons combine changes in atmosphere and ground. Isolating either effect would require more runs in which only that component changes.

## Historical design

The original implementation used Geant4 with `FTFP_BERT_HP`. Each environment has 25 batches of 10,000 events. A point source at 1 km emits isotropically. The historical generator called `G4Poisson` with means of 24 neutrons and 36 gamma rays. Geant4 11.2 uses a rounded Gaussian approximation at those means. Neutron energies follow a density proportional to $\sqrt{E}\exp(-E/T)$ with $T=1.3$ MeV and a cutoff at 20 MeV. Gamma energies take values 0.662 or 1.001 MeV with respective probabilities 0.05 and 0.95.

| Environment | Atmosphere | Ground |
| --- | --- | --- |
| Earth | N/O/Ar by mass, 1.225 kg/m³ at the surface, scale height 8.5 km | Concrete |
| Mars | CO₂, 0.020 kg/m³ at the surface, scale height 11 km | Silicon dioxide |
| Moon | Near-vacuum | Si/O/Fe mixture by mass, 45%/42%/13% |

The atmospheric slabs span 100 km in both horizontal directions and have 50 layers of 1 km each. Each density is evaluated at the midpoint as $\rho_0\exp(-z/H)$. The geometry is locally flat. The source lies on a nominal layer interface for Earth and Mars.

The detector has 50 coaxial rings of nominal width 980 m. The air layer extends from 1 mm to 11 mm above the ground. The subsurface scoring layer extends from 1 mm to 21 mm below it. Adjacent rings have a 1 μm radial clearance. The archived air normalisation used ideal annulus areas. The ground mass used the actual annular solids, including those clearances.

## What an entry means

The historical scorer increments a count at a geometry-boundary entry into an air ring. A returning track, an entry across a radial face or a secondary particle can increment the tally. The normalised observable for species $s$ in ring $i$ is

$$
Q_{s,i}=\frac{C_{s,i}}{N_s\,\pi(r_{i+1}^2-r_i^2)}.
$$

$N_s$ is the emitted count of that species in the run. It appears repeatedly in the ring CSV and is read once. $Q$ has units of entries per emitted particle per m². It carries no path-length weighting, and it is unsuitable as a unique-track probability. A secondary of one species may also arise from the other source species.

The original detector used the pre-step boundary and kinetic energy but took direction from the current track. As the [Geant4 tracking guide](https://geant4.web.cern.ch/documentation/dev/faq_html/FAQ/tracksAndSteps.html) explains, the track can reflect the completed step. A direction change during that step can affect classification. The new [event probe](simulation/README.md) takes the sign at entry and counts sign disagreements. The historical files cannot resolve this distinction retrospectively.

## Straight-ray comparison

For a source height $h$ above a plane, the fraction of all isotropic directions intercepted by the annulus $[a,b]$ is its solid angle divided by $4\pi$.

$$
P(a,b;h)=\frac{1}{2}\left(\frac{h}{\sqrt{h^2+a^2}}-\frac{h}{\sqrt{h^2+b^2}}\right).
$$

The [implementation](planetary_transport/physics.py) rationalises the subtraction for small or narrow annuli. The nominal 49 km disc at $h=1$ km intercepts 0.4897980427 of the rays. A second calculation projects 200,000 uniformly spaced direction-cosine midpoints onto the plane. Every annulus agrees to within one weighted ray, the expected discretisation limit for one interval on that grid.

The downward ratio is $\sum_i C_{s,i}/(N_s P)$. The analytic reference counts at most one direct arrival per emitted particle. No corresponding positive direct upward prediction exists. The ratio therefore appears only for downward rows. The historical export inferred edges from rounded areas, while this implementation uses the nominal 980 m widths. The resulting whole-disc ratios agree within $10^{-11}$.

## Batch uncertainty and influence

Each estimate uses all successful batches. For a ratio of summed quantities,

$$
\widehat\theta=\frac{\sum_b A_b}{\sum_b B_b},\qquad
\widehat\theta_{(-j)}=\frac{\sum_{b\ne j} A_b}{\sum_{b\ne j} B_b}.
$$

The jackknife standard error for $m=25$ equal-event batches is

$$
\mathrm{SE}=\sqrt{\frac{m-1}{m}\sum_j \left(\widehat\theta_{(-j)}-\overline{\theta}_{(-)}\right)^2}.
$$

The centre in the error formula is the arithmetic mean of all delete-one estimates. The reported point estimate is the pooled ratio. The [Astropy jackknife implementation](https://docs.astropy.org/en/stable/_modules/astropy/stats/jackknife.html) gives the same standard error convention. No third-party statistics package is needed here.

- For an air rate, each numerator is the entry count and its paired denominator is the actual emitted count. For upward/downward ratios, both counts come from the same batch. Deleting a batch preserves dependence within it.
- For ground deposition, estimate joules per event by batch, multiply its error by 250,000 and divide by the fixed scored mass for material dose. A whole-disc dose uses total energy divided by total mass.
- An empty denominator yields a missing ratio. A zero numerator with a positive denominator yields a point estimate of zero. An error is withheld when fewer than two batches contribute a positive value on either side. Even where calculable, sparse estimates can be unstable.
- The historical approximation $\sqrt{C}/N_s$ appears alongside the new rate errors. It treats the total as a Poisson count and the denominator as fixed. The two approaches need not give the same answer. For example, a shared denominator and within-history re-entry can affect the comparison in different directions.

Distinct seed pairs, unique count profiles and successful numerical reconciliation reduce the risk of duplicated data. They cannot establish independence. In particular, ten Mars batches have a final seed pair matching a retry. Keeping only the 15 Mars batches on their initial seed schedule changes the downward neutron rate by +0.0277% and the gamma rate by +0.0374%. That comparison is descriptive. It cannot recover discarded histories or rule out selection effects. See [batch influence](docs/influence.csv) and [integrated results](docs/integrated.csv).

## Spectral resolution

The historical histogram covers $0.001 \le E < 20$ MeV in 80 logarithmic bins. The difference between all entries and histogram entries gives the count outside the window. There is no saved split between underflow and overflow.

For a bin with count $c_k$ and edges $L_k,U_k$, the smallest possible in-window mean is $\sum c_k L_k/\sum c_k$. Replacing $L_k$ with $U_k$ gives an upper bound. The midpoint estimate uses $(L_k+U_k)/2$. All bounds are subject to the precision of the recorded edges.

For the in-window fraction below a threshold $T$, a conservative lower bound includes bins with $U_k\le T$. The upper bound includes any bin with $L_k<T$. A historical midpoint estimate uses bins centred below $T$. The thresholds are 1 MeV for neutrons and 0.2 MeV for gamma rays. These are **bounds on bin resolution**. They quantify neither sampling uncertainty nor energies outside the window. Per-batch spectra were not used.

## Finite aperture

Containment uses raw entry counts. Adding area-normalised densities would give too much weight to narrow inner rings. The result brackets the first annulus where the cumulative count reaches 90% of the entries inside the chosen aperture. It does not interpolate within a ring.

For downward Mars neutrons, the 49 km detection radius gives a 90% bracket of 28.42–29.40 km. Restricting the same data to 24.5 km retains 85.87% of the original count and moves its conditional bracket to 17.64–18.62 km. [Aperture results](docs/aperture.csv) provide five such cuts. They say nothing about unscored entries beyond 49 km.

## Scope

These are Monte Carlo comparisons of simplified surfaces under one prescribed source. No real planetary observations have been fitted. Material composition, atmospheric layering, curvature, the finite world boundary, source choice, nuclear data and physics-list uncertainty lie outside the batch error estimates. Agreement with a vacuum calculation tests geometry and normalisation. It does not establish the accuracy of transport in matter.
